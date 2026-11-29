#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fine-tune one BERT-Tiny sequence classifier and freeze its validation gate."""
import argparse
import math
from pathlib import Path
import platform
from time import perf_counter

from common import LABELS, LOCAL, MAX_LENGTH, MODEL_SHA256, REVISION, SEED, checked_split, digest, write_json
from metrics import freeze_threshold, score
from model import Predictor, cpu_threads, load_model, peak_rss_kib, tokenizer_for, torch
from transformers import get_linear_schedule_with_warmup


def collate_examples(rows, tokenizer):
    encoded = tokenizer([row["text"] for row in rows], truncation=False, verbose=False)
    usable = []
    for row, tokens, types, mask in zip(rows, encoded["input_ids"], encoded["token_type_ids"],
                                         encoded["attention_mask"], strict=True):
        if len(tokens) <= MAX_LENGTH:
            usable.append((dict(input_ids=tokens, token_type_ids=types, attention_mask=mask),
                           LABELS.index(row["label"])))
    return usable


def data_loader(examples, tokenizer, batch_size, shuffle=False):
    def collate(batch):
        texts, labels = zip(*batch, strict=True)
        return tokenizer.pad(list(texts), return_tensors="pt"), torch.tensor(labels)

    return torch.utils.data.DataLoader(examples, batch_size=batch_size, shuffle=shuffle,
                                       collate_fn=collate, generator=torch.Generator().manual_seed(SEED))


def epoch(model, batches, weights, optimizer=None, scheduler=None):
    model.train(optimizer is not None)
    total_loss, answers, predictions = 0.0, [], []
    with torch.set_grad_enabled(optimizer is not None):
        for inputs, labels in batches:
            logits = model(**inputs).logits
            loss = torch.nn.functional.cross_entropy(logits, labels, weight=weights)
            if optimizer is not None:
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                scheduler.step()
            total_loss += loss.item() * len(labels)
            answers.extend(LABELS[i] for i in labels.tolist())
            predictions.extend(LABELS[i] for i in logits.detach().argmax(-1).tolist())
    return total_loss / len(answers), score(answers, predictions)


def smoke_subset(rows):
    # Evenly sample all labels and keep the smoke checkpoint separate.
    return [row for label in LABELS for row in [r for r in rows if r["label"] == label][:4]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=LOCAL / "data")
    parser.add_argument("--pretrained", type=Path, default=LOCAL / "setup" / "pretrained")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=5e-5)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if args.epochs < 1 or args.batch_size < 1 or not math.isfinite(args.learning_rate) or args.learning_rate <= 0:
        parser.error("epochs, batch size and learning rate must be positive")
    output = args.output or LOCAL / ("smoke" if args.smoke else "checkpoint")
    if (output / "model.safetensors").exists():
        parser.error("output already contains a checkpoint; select a new output directory")

    started = perf_counter()
    cpu_threads(args.threads)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    if digest(args.pretrained / "model.safetensors") != MODEL_SHA256:
        parser.error("pretrained model does not match the pinned revision")
    train = checked_split(args.data, "train")
    validation = checked_split(args.data, "validation")
    if args.smoke:
        train, validation = smoke_subset(train), smoke_subset(validation)
    tokenizer = tokenizer_for(args.pretrained)
    model = load_model(args.pretrained, pretrained=True)
    training = collate_examples(train, tokenizer)
    checking = collate_examples(validation, tokenizer)
    batches = data_loader(training, tokenizer, args.batch_size, shuffle=True)
    valid_batches = data_loader(checking, tokenizer, args.batch_size)
    # Temper the skew from app, level and speech-act variants.
    counts = torch.bincount(torch.tensor([label for _, label in training]), minlength=len(LABELS))
    weights = counts.clamp(min=1).float().rsqrt()
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.learning_rate)
    epochs = 1 if args.smoke else args.epochs
    steps = epochs * len(batches)
    schedule = get_linear_schedule_with_warmup(optimizer, int(0.1 * steps), steps)
    history, best = [], (-1.0, -math.inf)
    for number in range(1, epochs + 1):
        train_loss, train_scores = epoch(model, batches, weights, optimizer, schedule)
        val_loss, val_scores = epoch(model, valid_batches, None)
        history.append(dict(epoch=number, train_loss=train_loss, validation_loss=val_loss,
                            train_online_accuracy=train_scores["accuracy"],
                            validation=val_scores))
        key = (val_scores["macro_f1"], -val_loss)
        if key > best:
            best, selected = key, number
            model.save_pretrained(output, safe_serialization=True)
            tokenizer.save_pretrained(output)
        print(f"epoch={number} train_loss={train_loss:.4f} val_loss={val_loss:.4f} "
              f"val_macro_f1={val_scores['macro_f1']:.4f}", flush=True)
    del model, optimizer, schedule
    predictor = Predictor(output, threshold=0.0)
    validation_rows = [dict(row, **predictor.predict(row["text"])) for row in validation]
    chosen, curve = freeze_threshold(validation_rows)
    gate = dict(
        threshold=chosen["threshold"], selection="maximum correct validation candidates with zero candidate errors",
        validation=chosen, dataset_manifest_sha256=digest(args.data / "manifest.json"),
        checkpoint_sha256=digest(output / "model.safetensors"), smoke=args.smoke,
    )
    write_json(output / "gate.json", gate)
    write_json(output / "validation-gate.json", dict(gate=gate, curve=curve, predictions=validation_rows))
    cpu_info = Path("/proc/cpuinfo").read_text().splitlines()
    cpu = next((line.split(":")[1].strip() for line in cpu_info if line.startswith("model name")), "")
    write_json(output / "training.json", dict(
        model_revision=REVISION, pretrained_sha256={name: digest(args.pretrained / name)
            for name in ("config.json", "vocab.txt", "model.safetensors")},
        parameters=sum(parameter.numel() for parameter in predictor.model.parameters()),
        weights_bytes=(output / "model.safetensors").stat().st_size, smoke=args.smoke,
        selected_epoch=selected, settings=dict(epochs=epochs, seed=SEED, batch_size=args.batch_size,
            learning_rate=args.learning_rate, warmup_steps=int(0.1 * steps), max_length=MAX_LENGTH,
            threads=args.threads, class_weight="inverse square root of training label frequency"),
        runtime=dict(seconds=perf_counter() - started, peak_rss_kib=peak_rss_kib(), cpu=cpu,
                     machine=platform.machine(), os=platform.platform(), python=platform.python_version(),
                     pytorch=str(torch.__version__)),
        input_counts=dict(train=len(train), train_overlength=len(train) - len(training),
                          validation=len(validation), validation_overlength=len(validation) - len(checking)),
        history=history,
    ))
    print(f"selected_epoch={selected} threshold={chosen['threshold']:.6f} "
          f"validation_candidates={chosen['accepted']}/{len(validation)}", flush=True)


if __name__ == "__main__":
    main()
