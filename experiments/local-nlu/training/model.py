# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline CPU BERT loading and whole-input prediction."""
import os
import resource
from time import perf_counter

# Set the offline flags before importing the library that reads them.
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                  TOKENIZERS_PARALLELISM="false", CUDA_VISIBLE_DEVICES="")

import torch
from transformers import BertForSequenceClassification, BertTokenizerFast

from common import LABELS, MAX_LENGTH, SUPPORTED

LIMITATIONS = ("Model scores are uncalibrated. Supported labels are unvalidated candidates. "
               "This classifier does not extract parameters, resolve applications, or execute actions.")


def cpu_threads(count):
    if count < 1:
        raise ValueError("CPU thread count must be positive")
    torch.set_num_threads(count)
    torch.set_num_interop_threads(1)


def peak_rss_kib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def tokenizer_for(directory):
    return BertTokenizerFast.from_pretrained(directory, local_files_only=True)


def load_model(directory, *, pretrained=False, output_loading_info=False):
    kwargs = {"local_files_only": True, "use_safetensors": True}
    if pretrained:
        kwargs.update(id2label=dict(enumerate(LABELS)),
                      label2id={label: i for i, label in enumerate(LABELS)})
    loaded = BertForSequenceClassification.from_pretrained(
        directory, output_loading_info=output_loading_info, **kwargs)
    model = (loaded[0] if output_loading_info else loaded).cpu()
    if tuple(model.config.id2label.values()) != LABELS:
        raise ValueError("unexpected classifier labels")
    return (model, loaded[1]) if output_loading_info else model


class Predictor:
    def __init__(self, directory, threshold):
        self.threshold = threshold
        started = perf_counter()
        self.tokenizer = tokenizer_for(directory)
        self.model = load_model(directory).eval()
        self.load_ms = (perf_counter() - started) * 1000

    @torch.inference_mode()
    def predict(self, text):
        start = perf_counter()
        tokens = self.tokenizer(text, truncation=False, verbose=False, return_tensors="pt") if text.strip() else None
        length = tokens["input_ids"].shape[-1] if tokens else 0
        label, scores = None, []
        if not length:
            reason = "blank_input"
        elif length > MAX_LENGTH:
            reason = "overlength"
        else:
            output = self.model(**tokens)
            values, indices = torch.softmax(output.logits[0], dim=-1).topk(3)
            scores = [{"label": LABELS[index], "score": value}
                      for value, index in zip(values.tolist(), indices.tolist(), strict=True)]
            label = scores[0]["label"]
            if label not in SUPPORTED:
                reason = "non_action_class"
            elif scores[0]["score"] < self.threshold:
                reason = "below_validation_threshold"
            else:
                reason = None
        return dict(input=text, predicted_label=label, top_candidates=scores,
                    score=scores[0]["score"] if scores else None, abstained=reason is not None,
                    abstention_reason=reason, tokens=length, inference_ms=(perf_counter() - start) * 1000,
                    limitations=LIMITATIONS)
