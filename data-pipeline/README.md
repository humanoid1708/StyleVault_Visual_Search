# Data pipeline (ETL)

1. Download the Kaggle dataset **Fashion Product Images (Small)** — `paramaggarwal/fashion-product-images-small`
   (≈44k products, 60×80 px images) and place it as:
   ```
   data-pipeline/raw/styles.csv
   data-pipeline/raw/images/<id>.jpg
   ```
2. Run the ETL (extract → transform → validate → load):
   ```bash
   pip install -r requirements.txt
   python etl.py                    # full catalog -> products_clean.csv + etl_report.json
   python etl.py --seed --index     # also load MongoDB and build the ML index
   python etl.py --max-products 5000  # stratified subset for quick local dev
   ```

What it handles: 22 rows whose product names contain unquoted commas (recovered, not dropped),
decode-validation of every image, de-duplication, the dataset's real gender / colour /
category labels, generated descriptions, and **deterministic synthetic prices** (the dataset
has none). Last run: 44,446 raw rows → 44,441 products (5 missing images), 142 article types.
