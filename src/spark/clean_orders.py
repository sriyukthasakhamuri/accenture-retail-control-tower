
from pathlib import Path

from pyspark.sql import SparkSession, DataFrame
from pyspark.sql import functions as F
from pyspark.sql.types import (
    StructType,
    StructField,
    StringType,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_PATH = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "raw"
    / "olist_orders_dataset.csv"
)

OUTPUT_PATH = PROJECT_ROOT / "data" / "spark_output"

ORDERS_SCHEMA = StructType([
    StructField("order_id", StringType(), True),
    StructField("customer_id", StringType(), True),
    StructField("order_status", StringType(), True),
    StructField("order_purchase_timestamp", StringType(), True),
    StructField("order_approved_at", StringType(), True),
    StructField("order_delivered_carrier_date", StringType(), True),
    StructField("order_delivered_customer_date", StringType(), True),
    StructField("order_estimated_delivery_date", StringType(), True),
])

TIMESTAMP_COLUMNS = [
    "order_purchase_timestamp",
    "order_approved_at",
    "order_delivered_carrier_date",
    "order_delivered_customer_date",
    "order_estimated_delivery_date",
]


def clean_orders(
    orders: DataFrame,
) -> tuple[DataFrame, DataFrame]:
    """Normalize and validate retail order records."""

    # Normalize string fields
    for column in [
        "order_id",
        "customer_id",
        "order_status",
    ]:
        orders = orders.withColumn(
            column,
            F.trim(F.col(column))
        )

    orders = orders.withColumn(
        "order_status",
        F.lower(F.col("order_status"))
    )

    # Detect invalid timestamps
    invalid_timestamp = F.lit(False)

    for column in TIMESTAMP_COLUMNS:
        parsed = F.try_to_timestamp(
            F.col(column),
            F.lit("yyyy-MM-dd HH:mm:ss")
        )

        invalid_timestamp = invalid_timestamp | (
            F.col(column).isNotNull()
            & parsed.isNull()
        )

    orders = orders.withColumn(
        "invalid_timestamp",
        invalid_timestamp
    )

    # Convert timestamps
    for column in TIMESTAMP_COLUMNS:
        orders = orders.withColumn(
            column,
            F.try_to_timestamp(
                F.col(column),
                F.lit("yyyy-MM-dd HH:mm:ss")
            )
        )

    # Identify duplicate order IDs
    duplicate_ids = (
        orders.groupBy("order_id")
        .count()
        .filter(F.col("count") > 1)
        .select("order_id")
        .withColumn("duplicate_id", F.lit(True))
    )

    orders = orders.join(
        duplicate_ids,
        on="order_id",
        how="left"
    )

    # Generate descriptive rejection reasons
    orders = orders.withColumn(
        "rejection_reason",
        F.concat_ws(
            "; ",
            F.when(
                F.col("order_id").isNull()
                | (F.col("order_id") == ""),
                "Missing order ID"
            ),
            F.when(
                F.col("customer_id").isNull()
                | (F.col("customer_id") == ""),
                "Missing customer ID"
            ),
            F.when(
                F.col("order_status").isNull()
                | (F.col("order_status") == ""),
                "Missing order status"
            ),
            F.when(
                F.col("order_purchase_timestamp").isNull(),
                "Missing or invalid purchase timestamp"
            ),
            F.when(
                F.col("invalid_timestamp"),
                "Invalid timestamp format"
            ),
            F.when(
                F.coalesce(
                    F.col("duplicate_id"),
                    F.lit(False)
                ),
                "Duplicate order ID"
            ),
        )
    )

    rejected = orders.filter(
        F.col("rejection_reason") != ""
    )

    clean = (
        orders.filter(F.col("rejection_reason") == "")
        .drop(
            "invalid_timestamp",
            "duplicate_id",
            "rejection_reason"
        )
    )

    return clean, rejected


def main():
    spark = (
        SparkSession.builder
        .appName("RetailOrderCleaning")
        .master("local[2]")
        .config("spark.sql.shuffle.partitions", "4")
        .getOrCreate()
    )

    try:
        spark.sparkContext.setLogLevel("WARN")

        orders = (
            spark.read
            .option("header", True)
            .option("enforceSchema", False)
            .schema(ORDERS_SCHEMA)
            .csv(str(DATA_PATH))
        )

        clean, rejected = clean_orders(orders)

        raw_count = orders.count()
        clean_count = clean.count()
        rejected_count = rejected.count()

        print("\n=== DATA QUALITY REPORT ===")
        print(f"Raw records: {raw_count}")
        print(f"Valid records: {clean_count}")
        print(f"Rejected records: {rejected_count}")

        if raw_count:
            print(
                f"Data quality rate: "
                f"{clean_count / raw_count * 100:.2f}%"
            )

        assert raw_count == clean_count + rejected_count

        clean.write.mode("overwrite").parquet(
            str(OUTPUT_PATH / "clean_orders")
        )

        rejected.write.mode("overwrite").parquet(
            str(OUTPUT_PATH / "rejected_orders")
        )

        print("\nParquet files saved successfully.")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
