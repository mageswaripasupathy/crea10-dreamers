
from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parents[2]
DATA_FILE = BASE_DIR / "data" / "Solvane_HydraVeil_Creator_Dataset_1000.xlsx"

OUTPUT_COLUMNS = [
    "eligible",
    "rejection_reason",
    "shortlist_rank",
    "shortlist_status",
]


def load_creators():
    if not DATA_FILE.exists():
        raise FileNotFoundError(
            f"Creator dataset not found: {DATA_FILE}"
        )

    df = pd.read_excel(
        DATA_FILE,
        sheet_name="Creator_Dataset"
    )

    # Remove previously calculated output fields.
    df = df.drop(
        columns=OUTPUT_COLUMNS,
        errors="ignore"
    )

    # Normalize missing values.
    df = df.where(pd.notna(df), None)

    return df


def load_markets():
    if not DATA_FILE.exists():
        raise FileNotFoundError(
            f"Creator dataset not found: {DATA_FILE}"
        )

    return pd.read_excel(
        DATA_FILE,
        sheet_name="Markets"
    )


if __name__ == "__main__":
    creators = load_creators()

    print("Total creators:", len(creators))
    print("Columns:", len(creators.columns))
    print("\nMarkets:")
    print(creators["market"].value_counts())
    print("\nSample:")
    print(creators[["creator_name", "market", "subscriber_count"]].head())
