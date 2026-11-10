# Notebooks

`train_colab.ipynb` trains the baseline models in Google Colab, so the laptop (the crawl server)
does not have to. Notebooks are for running and exploring; nothing in `src/` imports from here.

## One-time setup

1. **Make a read-only GitHub token.** GitHub > Settings > Developer settings > Personal access
   tokens > Fine-grained tokens > Generate new token. Under "Repository access" pick *Only select
   repositories* and choose this repo. Under "Repository permissions" set **Contents: Read-only**
   and leave everything else at "No access". Give it a short expiry (for example 90 days).
2. **Store it in Colab Secrets.** Open the notebook in Colab, click the key icon on the left,
   add a secret named `GH_TOKEN`, paste the token, and switch on "Notebook access". The token is
   never written into the notebook.
3. **Prepare Google Drive.** Create the folders `MyDrive/dnprice/gold/` and `MyDrive/dnprice/runs/`.
   Put the training file at `MyDrive/dnprice/gold/train.jsonl.gz` (made by `dn gold-export`; a `.parquet` file also works,
   just change the name in the notebook). Until it exists, the notebook
   uses clearly labelled synthetic data.
4. Open `train_colab.ipynb` in Colab (File > Open notebook > GitHub tab, or upload it) and choose
   Runtime > Run all. Each run writes `report.json` and `ridge_hedonic.joblib` to
   `MyDrive/dnprice/runs/<UTC timestamp>/`.

## Data rule

Crawled data stays in your own Google Drive. It never goes to GitHub: `data/` and parquet files
are not committed, and the notebook is saved without outputs.
