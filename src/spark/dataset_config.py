from dataclasses import dataclass
from pyspark.sql.types import StructType

from src.spark.schemas import SCHEMA_REGISTRY


@dataclass(frozen=True)
class DatasetConfig:
    name: str
    filename: str
    schema: StructType
    primary_keys: tuple[str, ...]
    required_columns: tuple[str, ...]


DATASET_CONFIG = {

    "orders": DatasetConfig(
        name="orders",
        filename="olist_orders_dataset.csv",
        schema=SCHEMA_REGISTRY["orders"],
        primary_keys=("order_id",),
        required_columns=(
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
        ),
    ),

    "customers": DatasetConfig(
        name="customers",
        filename="olist_customers_dataset.csv",
        schema=SCHEMA_REGISTRY["customers"],
        primary_keys=("customer_id",),
        required_columns=(
            "customer_id",
            "customer_unique_id",
        ),
    ),

    "order_items": DatasetConfig(
        name="order_items",
        filename="olist_order_items_dataset.csv",
        schema=SCHEMA_REGISTRY["order_items"],
        primary_keys=(
            "order_id",
            "order_item_id",
        ),
        required_columns=(
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "price",
            "freight_value",
        ),
    ),

    "payments": DatasetConfig(
        name="payments",
        filename="olist_order_payments_dataset.csv",
        schema=SCHEMA_REGISTRY["payments"],
        primary_keys=(
            "order_id",
            "payment_sequential",
        ),
        required_columns=(
            "order_id",
            "payment_sequential",
            "payment_type",
            "payment_value",
        ),
    ),

    "products": DatasetConfig(
        name="products",
        filename="olist_products_dataset.csv",
        schema=SCHEMA_REGISTRY["products"],
        primary_keys=("product_id",),
        required_columns=("product_id",),
    ),

    "sellers": DatasetConfig(
        name="sellers",
        filename="olist_sellers_dataset.csv",
        schema=SCHEMA_REGISTRY["sellers"],
        primary_keys=("seller_id",),
        required_columns=("seller_id",),
    ),

    "reviews": DatasetConfig(
        name="reviews",
        filename="olist_order_reviews_dataset.csv",
        schema=SCHEMA_REGISTRY["reviews"],
        primary_keys=(),
        required_columns=(
            "review_id",
            "order_id",
            "review_score",
        ),
    ),

    "geolocation": DatasetConfig(
        name="geolocation",
        filename="olist_geolocation_dataset.csv",
        schema=SCHEMA_REGISTRY["geolocation"],
        primary_keys=(),
        required_columns=(
            "geolocation_zip_code_prefix",
            "geolocation_lat",
            "geolocation_lng",
        ),
    ),

    "category_translation": DatasetConfig(
        name="category_translation",
        filename="product_category_name_translation.csv",
        schema=SCHEMA_REGISTRY["category_translation"],
        primary_keys=("product_category_name",),
        required_columns=(
            "product_category_name",
            "product_category_name_english",
        ),
    ),
}