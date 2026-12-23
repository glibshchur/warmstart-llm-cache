# Bitext questions

`questions.jsonl` is a changed subset of
[Bitext's retail ecommerce dataset](https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset)
(revision `12dd624`), published under the
[Community Data License Agreement, Sharing, Version 1.0](LICENSE). This file stays under that
agreement. The MIT licence on the rest of the repository doesn't cover it.

**What was changed:** questions with swearing were removed, Bitext's replies were removed, and
each question was given the label of the answer it needs in this project's made-up store. The
wording, typos included, is Bitext's.

`rules.yaml` holds the labelling rules, and is this project's own work. To rebuild the file,
download the CSV from the link above and run `make bitext CSV=path/to/the.csv`.
