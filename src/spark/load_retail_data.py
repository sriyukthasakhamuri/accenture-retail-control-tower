
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_PATH = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "raw"
    / "olist_orders_dataset.csv"
)


def main():
    spark = (
        SparkSession.builder
        .appName("RetailDataIngestion")
        .master("local[2]")
        .getOrCreate()
    )

    try:
        spark.sparkContext.setLogLevel("WARN")

        if not DATA_PATH.exists():
            raise FileNotFoundError(DATA_PATH)

        orders = (
            spark.read
            .option("header", True)
            .option("inferSchema", True)
            .csv(str(DATA_PATH))
        )

        print("\n=== SAMPLE ORDERS ===")
        orders.show(5, truncate=False)

        print("\n=== DATA SCHEMA ===")
        orders.printSchema()

        print("\n=== DATASET STATISTICS ===")
        print(f"Total rows: {orders.count()}")
        print(f"Total columns: {len(orders.columns)}")
        print(f"Partitions: {orders.rdd.getNumPartitions()}")

        print("\n=== ORDER STATUS DISTRIBUTION ===")

        status_summary = (
            orders
            .groupBy("order_status")
            .agg(F.count("*").alias("total_orders"))
            .orderBy(F.desc("total_orders"))
        )

        status_summary.show()

        print("\n=== DELIVERED ORDERS ===")

        delivered_orders = orders.filter(
            F.col("order_status") == "delivered"
        )

        print(f"Delivered orders: {delivered_orders.count()}")

        print("\n=== SPARK EXECUTION PLAN ===")
        status_summary.explain()

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
