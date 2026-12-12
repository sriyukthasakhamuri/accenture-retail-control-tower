
from pyspark.sql import SparkSession


def main():
    spark = (
        SparkSession.builder
        .appName("RetailControlTower")
        .master("local[2]")
        .config("spark.driver.memory", "2g")
        .getOrCreate()
    )

    try:
        spark.sparkContext.setLogLevel("WARN")

        print("Spark session created successfully")
        print(f"Spark version: {spark.version}")
        print(f"Application name: {spark.sparkContext.appName}")
        print(f"Master: {spark.sparkContext.master}")

        data = [
            ("ORD001", "Delivered", 150.00),
            ("ORD002", "Shipped", 250.00),
            ("ORD003", "Delivered", 100.00),
            ("ORD004", "Cancelled", 75.00),
        ]

        columns = ["order_id", "order_status", "order_value"]

        df = spark.createDataFrame(data, columns)

        print("\nSample retail orders:")
        df.show()

        print("\nDataFrame schema:")
        df.printSchema()

        print(f"\nTotal records: {df.count()}")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
