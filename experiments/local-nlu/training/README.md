# Isle NLU training experiment

See the [label contract](../docs/milestone8.1-design.md) and [measured results](../docs/milestone8.1-results.md). Run commands from `experiments/local-nlu/`. Keep the environment, expanded datasets, checkpoints and reports under the ignored `local/training/` directory.

## Setup and dependency provenance

The tested environment was Linux x86_64 with CPython 3.12.12 and pip 25.2. The pinned [Astral standalone Python build](https://github.com/astral-sh/python-build-standalone/releases/tag/20251014) provides a local interpreter when the system interpreter lacks compatible wheels. Its archive digest matches the GitHub release asset metadata. CPython uses the PSF license and ships its scope and bundled notices in the archive. The bundled pip uses MIT. The training stack uses PyTorch 2.7.1+cpu for optimization and inference, Transformers 4.52.4 for the BERT architecture and tokenizer API, and Safetensors 0.5.3 for weight storage.

Only three files from [Google's Apache-2.0 BERT-Tiny release](https://huggingface.co/google/bert_uncased_L-2_H-128_A-2/tree/30b0a37ccaaa32f332884b96992754e246e48c5f) are needed. The configuration supplies the architecture, the vocabulary supplies uncased WordPiece tokenization, and the FP32 Safetensors file initializes the encoder. The weight hash matches the publisher's file metadata. Setup uses direct HTTPS downloads. Loading uses local model and tokenizer classes and local files.

The [requirements lock](requirements.txt) records the exact versions and wheel SHA-256 hashes for all 25 packages. The actual setup retrieved the CPU wheel from the PyTorch CPU index and the other wheels from PyPI. All 25 local hashes matched the published PyPI release digests or the official CPU index. The ignored `local/training/setup/verified-wheels.json` records each wheel URL, publisher digest and available embedded license metadata. The main license declarations and purposes are below.

| Packages | License | Purpose |
|---|---|---|
| torch | BSD-3-Clause | CPU tensors and training |
| transformers, tokenizers, safetensors | Apache-2.0 | BERT model, WordPiece tokenizer and tensor serialization |
| huggingface_hub, hf-xet | Apache-2.0 | Transformers dependency. Offline experiment uses direct local paths. |
| numpy | BSD-3-Clause with bundled notices | Array support |
| sympy, mpmath, networkx | BSD-3-Clause | PyTorch dependency closure |
| Jinja2, MarkupSafe, fsspec, idna | BSD-3-Clause | Formatting, file and HTTP dependency closure |
| filelock, setuptools, charset-normalizer, urllib3, PyYAML | MIT | Packaging, parsing, locking and HTTP dependency closure |
| requests | Apache-2.0 | HTTP dependency |
| certifi | MPL-2.0 | Certificate bundle |
| packaging | Apache-2.0 OR BSD-2-Clause | Version parsing |
| regex | Apache-2.0 AND CNRI-Python | Text processing |
| tqdm | MPL-2.0 AND MIT | Progress reporting dependency |
| typing_extensions | PSF-2.0 | Typing support |

These setup commands download the pinned artifacts on a clean checkout. Skip downloads for files already present and verified. Nothing installs into the host Python.

```sh
setup=local/training/setup
mkdir -p "$setup/wheels" "$setup/pretrained"
release=https://github.com/astral-sh/python-build-standalone/releases/download/20251014
archive=cpython-3.12.12%2B20251014-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
curl -fLsS --retry 2 "$release/$archive" -o "$setup/python.tar.gz"
printf '%s  %s\n' c74addcd1b033a6e4d60ead3ab47fcc995569027e01d3061c4a934f363c4a0cf \
  "$setup/python.tar.gz" | sha256sum -c
tar -xzf "$setup/python.tar.gz" -C "$setup"
"$setup/python/bin/python3" -m venv local/training/.venv
py=local/training/.venv/bin/python
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1

sed -n '/^torch==/p' training/requirements.txt > "$setup/torch.txt"
sed '/^torch==/d' training/requirements.txt > "$setup/pypi.txt"
"$py" -m pip download --only-binary=:all: --no-deps --require-hashes \
  --index-url https://download.pytorch.org/whl/cpu -d "$setup/wheels" -r "$setup/torch.txt"
"$py" -m pip download --only-binary=:all: --no-deps --require-hashes \
  --index-url https://pypi.org/simple -d "$setup/wheels" -r "$setup/pypi.txt"
"$py" -m pip install --no-index --only-binary=:all: --find-links "$setup/wheels" \
  --require-hashes -r training/requirements.txt
"$py" -m pip check

repo=https://huggingface.co/google/bert_uncased_L-2_H-128_A-2
revision=30b0a37ccaaa32f332884b96992754e246e48c5f
for file in config.json vocab.txt model.safetensors; do
  curl -fLsS --retry 2 "$repo/resolve/$revision/$file" -o "$setup/pretrained/$file"
done
(cd "$setup/pretrained" && sha256sum -c <<'SUMS'
508e1f01aae55d73355cbdd82609be2f43ba5a0d3428837adbe56cf8391f8b39  config.json
07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3  vocab.txt
7fb69ad9f6866d8983183c930e33828f326470bf6ad8bbb2ad4ed957a92e9414  model.safetensors
SUMS
)
```

## Corpus and audit

The three [authored source files](corpus/) are the reproducible inputs for dataset preparation. A header gives the family, label and annotation tags for the utterances under it. These English utterances, paraphrase families and slot choices are AI-authored. There was an annotation review against the written contract and automated integrity checks. There was no independent human review.

- Each split has its own families. App names and numeric slot pools are separated by split. Validation and test use independently written predicates and constructions, including “spin up,” “rein in,” “goose” and “stand down” in test. This holds out the experiment's wording. WordPiece pretraining exposure is unknown.
- An authored stem can use one slot. Slot draws are deterministic and bounded. The training set also uses a limited set of speech-act frames around training-only stems to contrast commands with prohibitions, questions, reported speech and hypotheticals.
- Preparation excludes normalized historical wording, checks duplicates and contradictory labels, and fails on cross-split family or masked-template overlap. It reports advisory pairs with at least four shared unique masked tokens and Jaccard similarity of at least 0.8. This catches literal reuse and some near duplicates. Shared semantic constructions can survive these checks. Family tags describe the source group and can overlap.
- Assisted transcripts and benchmark datasets supply an exclusion list during preparation and a historical comparison after selection. The canonical minimal pairs and M7.1 probes are grouped in the regression evaluation. Their wording did not seed the held-out corpus.
- `local/training/data/manifest.json` records input and output hashes, provenance, counts, origin, family and label distributions. The train and validation splits are the only datasets opened by the trainer. Test scoring requires a gate whose dataset manifest and checkpoint hashes match. The generated files reproduced byte-for-byte on a second preparation run.

## Offline reproduction

The commands were run behind a Linux network namespace with `unshare -Urn`. The Python model path also forces offline Hugging Face loading. Training runs on CPU with four intra-op threads and evaluation uses one. Choose new output directories for repeat training when a checkpoint already exists.

```sh
py=local/training/.venv/bin/python
unshare -Urn "$py" -B training/prepare_dataset.py
unshare -Urn "$py" -B training/train.py --smoke --output local/training/smoke-verified
unshare -Urn "$py" -B training/train.py
unshare -Urn "$py" -B training/train.py --epochs 12 --learning-rate 3e-4 \
  --output local/training/checkpoint-lr3e4
unshare -Urn "$py" -B -m unittest discover -s training -v
unshare -Urn "$py" -B training/evaluate.py
```

Full evaluation uses the saved M7.1 quality and assisted reports, the saved assisted transcript dataset, the unchanged common catalog and the exact M7.1 release binary whose SHA-256 is in both reports. Use `--binary` to point to a copy of that binary. The evaluator checks the hashes and replays the baseline through the existing offline JSONL transport. Use the [M7.1 reproduction notes](../docs/milestone7.1-review.md) for baseline context.

The selected checkpoint is in `local/training/checkpoint-lr3e4/`. Each checkpoint has `training.json` for epoch losses and validation metrics, `gate.json` for the frozen cutoff, and `validation-gate.json` for the validation sweep and predictions. `local/training/evaluation.json` contains detailed metrics and original-input-level predictions. A supported output is a candidate for downstream validation.

```sh
unshare -Urn local/training/.venv/bin/python -B training/predict.py <<'REQUESTS'
Could you amp up the computer's playback a smidge?
Turn the volume down to 50%.
Don't turn the volume up.
How does screen locking work?
REQUESTS
```
