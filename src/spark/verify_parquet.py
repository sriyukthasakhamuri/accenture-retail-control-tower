
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F


PROJECT_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_PATH = PROJECT_ROOT / "data" / "spark_output"

RAW_PATH = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "raw"
    / "olist_orders_dataset.csv"
)


def main():
    spark = (
        SparkSession.builder
        .appName("RetailParquetVerification")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )

    try:
        spark.sparkContext.setLogLevel("WARN")

        raw = (
            spark.read
            .option("header", True)
            .csv(str(RAW_PATH))
        )

        clean = spark.read.parquet(
            str(OUTPUT_PATH / "clean_orders")
        )

        rejected = spark.read.parquet(
            str(OUTPUT_PATH / "rejected_orders")
        )

        raw_count = raw.count()
        clean_count = clean.count()
        rejected_count = rejected.count()

        print("\n=== PARQUET VERIFICATION ===")
        print(f"Raw records: {raw_count}")
        print(f"Clean records: {clean_count}")
        print(f"Rejected records: {rejected_count}")

        if raw_count:
            quality_rate = clean_count / raw_count * 100
            print(f"Data quality rate: {quality_rate:.2f}%")

        print("\n=== STORED SCHEMA ===")
        clean.printSchema()

        print("\n=== ORDER STATUS DISTRIBUTION ===")

        (
            clean.groupBy("order_status")
            .count()
            .orderBy(F.desc("count"))
            .show()
        )

        print("\n=== VALIDATION CHECKS ===")

        assert raw_count > 0, "Source dataset is empty"

        assert raw_count == clean_count + rejected_count, (
            "Record reconciliation failed"
        )

        print("PASS: Record reconciliation")

        assert clean_count > 0, "No valid records found"

        print("PASS: Clean dataset is not empty")

        assert clean.filter(
            F.col("order_id").isNull()
            | (F.trim(F.col("order_id")) == "")
        ).count() == 0, "Missing order IDs found"

        print("PASS: Required order IDs")

        assert (
            clean.groupBy("order_id")
            .count()
            .filter(F.col("count") > 1)
            .count()
        ) == 0, "Duplicate order IDs found"

        print("PASS: Order ID uniqueness")

        assert clean.filter(
            F.col("order_purchase_timestamp").isNull()
        ).count() == 0, "Missing purchase timestamps"

        print("PASS: Required timestamps")

        print("\nAll verification checks passed!")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
