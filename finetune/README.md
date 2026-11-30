# Fine-tuning FunctionGemma

From the repository root, after setup, run:

```sh
python -m finetune.build_dataset
python -m finetune.train
python -m finetune.evaluate --local finetune/output/filter-v2/adapter
python -m finetune.sync --llama-cpp /path/to/llama.cpp
```

- Use Python 3.12 and install `finetune/requirements.txt` in the project environment. Install the PyTorch 2.13.0 build for your hardware if you need CUDA.
- Accept the [FunctionGemma license](https://huggingface.co/google/functiongemma-270m-it) and run `hf auth login`.
- Check out [llama.cpp b10566](https://github.com/ggml-org/llama.cpp/releases/tag/b10566) and add its `llama-export-lora` executable to PATH. Use the same release for the checkout and executable. The CMake target is `llama-export-lora`.
- Connect to the school network or VPN for publishing. The script uses `config/llm.yaml` or the `OLLAMA_HOST` environment variable.

The first command rebuilds the seed-7 splits in `finetune/data/filter-v2/`. The generator creates 8,100 synthetic training rows plus the handwritten seeds, 900 validation rows, and 1,000 test rows. Do this before training. The dataset uses the application's tool schema and includes English, Danish, German and Catalan queries. Questions about the results of the previous answer, such as "why is number 3 not first?" or "why did you not show Tatort?", are trained to call `llm_answer`: the direct answer explains them from the search details the chat page sends with each earlier turn. Catalogue examples combine source, audio language and duration without a live argument. Live guide examples include ZDF and audio where the guide supplies it. Catalogue examples include ZDF alongside ARD and 3Cat. Duration limits are inclusive, in whole minutes, and checked against metadata stored in seconds. The filter examples distinguish audio, subtitles, reply language, and language mentioned as part of a plot. They also cover title plus subtitle, plot plus duration, and dated live requests with an explicit source and channel. The filter families reserve separate wording for the test split.

Training starts from the pinned base revision with a fresh rank-16 LoRA adapter. It trains for six epochs and exports the checkpoint with the lowest validation loss to `finetune/output/filter-v2/adapter/`. Select the checkpoint from this run’s validation curve.

For a short follow-up on the saved adapter, run `python -m finetune.test_train`. It trains one epoch on paired audio, subtitle and reply-language requests, dated live examples and a sample of the original training data. Each run writes its candidate adapter and a before/after report for 160 sampled test questions to a separate `one-epoch-probe-*` directory. The chat keeps using its configured Ollama tag.

At the end of training, open `finetune/output/filter-v2/loss_by_epoch.png` to see both loss curves and the selected epoch. Training loss includes every batch as the model updates. Validation loss is measured after the last update of each epoch. Both average the tool-call losses of the batches weighted by batch size. The values and selected epoch are also saved in `finetune/output/filter-v2/training_log.json`.

Sync merges that adapter with [Ollama's full-precision FunctionGemma GGUF](https://ollama.com/library/functiongemma:270m-it-fp16) and restores the BPE tokenizer used in training. For existing adapters, sync gets the tokenizer from the pinned Hugging Face revision if it is missing from `finetune/output/filter-v2/base_config/`. It checks exact tool calls on a temporary model before publishing to the tag in `config/decision.yaml`. Jenkins serves the model on its existing Ollama instance. The chat selects it at startup.

## Evaluation and benchmark

```sh
python -m finetune.evaluate --local finetune/output/filter-v2/adapter
python -m finetune.evaluate
python -m finetune.benchmark
```

Evaluation reports tool choice, exact calls and argument F1 by intent and language. The benchmark compares the configured baseline and fine-tuned models on the same questions, with the same prompt and tools. Both default to the test split and save results under `finetune/output/filter-v2/`.

The benchmark also prints hard-filter exact match, precision, recall and F1 for questions that should search. Search text and title, description, genre and keyword search terms are excluded from this score. Search questions with no expected hard filters still count, so invented constraints reduce the score. Both reports store the filter table under `filter_summary`.

The benchmark also writes `finetune/output/filter-v2/before_after_test.json` for the before/after tables in the report. It has one row per group in `summary` (all questions, each language, each kind of question) with base, fine-tuned and change for parsed, tool, exact, precision, recall and F1. It also counts the questions fine-tuning fixed or broke in `outcomes`, has the tool confusion and speed of both models, and lists every question with both calls in `questions`. `meta` records the models, dataset seed, git commit and date. Load the summary as one flat table with:

```python
import json, pandas as pd
report = json.load(open("finetune/output/filter-v2/before_after_test.json"))
table = pd.json_normalize(report["summary"])
```

`finetune/output/` is not committed. Use `--output` to write the reports elsewhere, for example a folder you commit with the report.
