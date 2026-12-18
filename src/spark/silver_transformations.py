
from pyspark.sql import DataFrame, Column
from pyspark.sql import functions as F


TIMESTAMP_FORMAT = "yyyy-MM-dd HH:mm:ss"

BRAZIL_STATES = (
    "AC", "AL", "AP", "AM", "BA", "CE",
    "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI",
    "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
)

VALID_ORDER_STATUSES = (
    "created",
    "approved",
    "invoiced",
    "processing",
    "shipped",
    "delivered",
    "unavailable",
    "canceled",
)

VALID_PAYMENT_TYPES = (
    "credit_card",
    "debit_card",
    "boleto",
    "voucher",
    "not_defined",
)


# ============================================================
# SHARED TRANSFORMATION UTILITIES
# ============================================================

def normalize_text(
    df: DataFrame,
    columns: list[str],
    uppercase: bool = False,
) -> DataFrame:

    for column in columns:

        value = F.trim(F.col(column))

        value = (
            F.upper(value)
            if uppercase
            else F.lower(value)
        )

        df = df.withColumn(
            column,
            F.when(
                value == "",
                F.lit(None).cast("string"),
            ).otherwise(value),
        )

    return df


def normalize_zip_code(
    df: DataFrame,
    column: str,
) -> DataFrame:

    value = F.trim(F.col(column))

    return df.withColumn(
        column,
        F.when(
            value.rlike(r"^[0-9]{1,5}$"),
            F.lpad(value, 5, "0"),
        ).otherwise(value),
    )


def parse_timestamps(
    df: DataFrame,
    columns: list[str],
) -> tuple[DataFrame, list[Column]]:

    reasons = []
    temporary_columns = []

    for column in columns:

        parsed = F.try_to_timestamp(
            F.trim(F.col(column)),
            F.lit(TIMESTAMP_FORMAT),
        )

        flag = f"_invalid_{column}"

        df = df.withColumn(
            flag,
            F.col(column).isNotNull()
            & parsed.isNull(),
        )

        reasons.append(
            F.when(
                F.col(flag),
                f"Invalid timestamp: {column}",
            )
        )

        temporary_columns.append(flag)

        df = df.withColumn(column, parsed)

    return df, reasons


def add_business_reasons(
    df: DataFrame,
    reasons: list[Column],
) -> DataFrame:

    if reasons:
        df = df.withColumn(
            "_business_rejection_reason",
            F.concat_ws("; ", *reasons),
        )
    else:
        df = df.withColumn(
            "_business_rejection_reason",
            F.lit(""),
        )

    temporary_columns = [
        column
        for column in df.columns
        if column.startswith("_invalid_")
    ]

    return df.drop(*temporary_columns)


def invalid_numeric(column: str) -> Column:

    value = F.col(column)

    return value.isNotNull() & (
        F.isnan(value.cast("double"))
        | (F.abs(value.cast("double")) == float("inf"))
        | (value < 0)
    )


# ============================================================
# 1. ORDERS
# ============================================================

def transform_orders(df: DataFrame) -> DataFrame:

    df = normalize_text(
        df,
        ["order_status"],
    )

    df, reasons = parse_timestamps(
        df,
        [
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
    )

    reasons.extend([
        F.when(
            ~F.col("order_status").isin(
                *VALID_ORDER_STATUSES
            ),
            "Invalid order status",
        ),
        F.when(
            F.col("order_purchase_timestamp").isNull(),
            "Missing or invalid purchase timestamp",
        ),
    ])

    return add_business_reasons(df, reasons)


# ============================================================
# 2. CUSTOMERS
# ============================================================

def transform_customers(df: DataFrame) -> DataFrame:

    df = normalize_text(
        df,
        ["customer_city"],
    )

    df = normalize_text(
        df,
        ["customer_state"],
        uppercase=True,
    )

    df = normalize_zip_code(
        df,
        "customer_zip_code_prefix",
    )

    reasons = [
        F.when(
            ~F.col("customer_state").isin(
                *BRAZIL_STATES
            ),
            "Invalid customer state",
        ),
        F.when(
            ~F.col("customer_zip_code_prefix").rlike(
                r"^[0-9]{5}$"
            ),
            "Invalid customer ZIP code",
        ),
    ]

    return add_business_reasons(df, reasons)


# ============================================================
# 3. ORDER ITEMS
# ============================================================

def transform_order_items(df: DataFrame) -> DataFrame:

    df, reasons = parse_timestamps(
        df,
        ["shipping_limit_date"],
    )

    reasons.extend([
        F.when(
            F.col("order_item_id") <= 0,
            "Invalid order item ID",
        ),
        F.when(
            F.col("price") < 0,
            "Negative product price",
        ),
        F.when(
            F.col("freight_value") < 0,
            "Negative freight value",
        ),
    ])

    return add_business_reasons(df, reasons)


# ============================================================
# 4. PAYMENTS
# ============================================================

def transform_payments(df: DataFrame) -> DataFrame:

    df = normalize_text(
        df,
        ["payment_type"],
    )

    reasons = [
        F.when(
            F.col("payment_sequential") <= 0,
            "Invalid payment sequence",
        ),
        F.when(
            ~F.col("payment_type").isin(
                *VALID_PAYMENT_TYPES
            ),
            "Invalid payment type",
        ),
        F.when(
            F.col("payment_installments") < 0,
            "Negative payment installments",
        ),
        F.when(
            F.col("payment_value") < 0,
            "Negative payment value",
        ),
    ]

    return add_business_reasons(df, reasons)


# ============================================================
# 5. PRODUCTS
# ============================================================

def transform_products(df: DataFrame) -> DataFrame:

    df = normalize_text(
        df,
        ["product_category_name"],
    )

    numeric_columns = [
        "product_name_lenght",
        "product_description_lenght",
        "product_photos_qty",
        "product_weight_g",
        "product_length_cm",
        "product_height_cm",
        "product_width_cm",
    ]

    reasons = [
        F.when(
            invalid_numeric(column),
            f"Invalid numeric value: {column}",
        )
        for column in numeric_columns
    ]

    return add_business_reasons(df, reasons)


# ============================================================
# 6. SELLERS
# ============================================================

def transform_sellers(df: DataFrame) -> DataFrame:

    df = normalize_text(
        df,
        ["seller_city"],
    )

    df = normalize_text(
        df,
        ["seller_state"],
        uppercase=True,
    )

    df = normalize_zip_code(
        df,
        "seller_zip_code_prefix",
    )

    reasons = [
        F.when(
            ~F.col("seller_state").isin(
                *BRAZIL_STATES
            ),
            "Invalid seller state",
        ),
        F.when(
            ~F.col("seller_zip_code_prefix").rlike(
                r"^[0-9]{5}$"
            ),
            "Invalid seller ZIP code",
        ),
    ]

    return add_business_reasons(df, reasons)


# ============================================================
# 7. REVIEWS
# ============================================================

def transform_reviews(df: DataFrame) -> DataFrame:

    df, reasons = parse_timestamps(
        df,
        [
            "review_creation_date",
            "review_answer_timestamp",
        ],
    )

    reasons.append(
        F.when(
            ~F.col("review_score").between(1, 5),
            "Review score outside valid range",
        )
    )

    return add_business_reasons(df, reasons)


# ============================================================
# 8. GEOLOCATION
# ============================================================

def transform_geolocation(df: DataFrame) -> DataFrame:

    df = normalize_text(
        df,
        ["geolocation_city"],
    )

    df = normalize_text(
        df,
        ["geolocation_state"],
        uppercase=True,
    )

    df = normalize_zip_code(
        df,
        "geolocation_zip_code_prefix",
    )

    reasons = [
        F.when(
            ~F.col("geolocation_lat").between(-90, 90),
            "Invalid latitude",
        ),
        F.when(
            ~F.col("geolocation_lng").between(-180, 180),
            "Invalid longitude",
        ),
        F.when(
            ~F.col("geolocation_state").isin(
                *BRAZIL_STATES
            ),
            "Invalid geolocation state",
        ),
        F.when(
            ~F.col("geolocation_zip_code_prefix").rlike(
                r"^[0-9]{5}$"
            ),
            "Invalid geolocation ZIP code",
        ),
    ]

    return add_business_reasons(df, reasons)


# ============================================================
# 9. CATEGORY TRANSLATION
# ============================================================

def transform_category_translation(
    df: DataFrame,
) -> DataFrame:

    df = normalize_text(
        df,
        [
            "product_category_name",
            "product_category_name_english",
        ],
    )

    return add_business_reasons(df, [])


# ============================================================
# CENTRALIZED TRANSFORMATION REGISTRY
# ============================================================

TRANSFORMATION_REGISTRY = {
    "orders": transform_orders,
    "customers": transform_customers,
    "order_items": transform_order_items,
    "payments": transform_payments,
    "products": transform_products,
    "sellers": transform_sellers,
    "reviews": transform_reviews,
    "geolocation": transform_geolocation,
    "category_translation": transform_category_translation,
}


def apply_transformations(
    df: DataFrame,
    dataset_name: str,
) -> DataFrame:

    if dataset_name not in TRANSFORMATION_REGISTRY:
        raise ValueError(
            f"No transformation registered for: "
            f"{dataset_name}"
        )

    transformation = TRANSFORMATION_REGISTRY[
        dataset_name
    ]

    return transformation(df)
