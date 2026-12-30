"""Exploratory Data Analysis script for Zomato Dataset.csv."""
from pathlib import Path
import pandas as pd
import numpy as np

CSV_PATH = Path(__file__).resolve().parent.parent / "Zomato Dataset.csv"

def main():
    df = pd.read_csv(CSV_PATH)
    print(f"Shape: {df.shape}")
    print(f"\nColumns ({len(df.columns)}): {list(df.columns)}")
    print(f"\nDuplicate IDs: {df['ID'].duplicated().sum()}")
    print(f"Duplicate rows: {df.duplicated().sum()}")

    print("\n--- Missing Values ---")
    for col in df.columns:
        nulls = df[col].isna().sum()
        str_nan = (df[col].astype(str).str.strip().str.lower().isin(["nan", "null", "none", ""])).sum()
        print(f"  {col:30s}: dtype={str(df[col].dtype):10s} nulls={nulls:5d} str_nan={str_nan:5d} nunique={df[col].nunique()}")

    print("\n--- Target: Time_taken (min) ---")
    print(df["Time_taken (min)"].describe())

    print("\n--- Categorical Value Counts ---")
    for col in ["Weather_conditions", "Road_traffic_density", "Type_of_order", "Type_of_vehicle", "Festival", "City", "Vehicle_condition", "multiple_deliveries"]:
        if col in df.columns:
            print(f"\n{col}:")
            print(df[col].value_counts(dropna=False).head(15).to_string())

    print("\n--- Coordinate Ranges ---")
    for col in ["Restaurant_latitude", "Restaurant_longitude", "Delivery_location_latitude", "Delivery_location_longitude"]:
        s = df[col]
        print(f"  {col:30s}: min={s.min():.4f} max={s.max():.4f} zeros={(s==0).sum()} neg={(s<0).sum()}")

    print("\n--- Sample Odd Time Formats ---")
    for col in ["Time_Orderd", "Time_Order_picked"]:
        s = df[col].dropna().astype(str).str.strip()
        non_hhmm = s[~s.str.match(r"^\d{1,2}:\d{2}(:\d{2})?$")]
        print(f"  {col}: total_non_null={len(s)}, non_HH:MM={len(non_hhmm)}, samples={non_hhmm.head(8).tolist()}")

    print("\n--- Date Range ---")
    dates = pd.to_datetime(df["Order_Date"], format="%d-%m-%Y", errors="coerce")
    print(f"  min={dates.min()} max={dates.max()} unique_dates={dates.nunique()} invalid={dates.isna().sum()}")
    print(f"  Unique Delivery_person_ID prefixes (cities): {df['Delivery_person_ID'].astype(str).str.extract(r'^([A-Z]+)RES')[0].nunique()}")
    print(df['Delivery_person_ID'].astype(str).str.extract(r'^([A-Z]+)RES')[0].value_counts().head(25).to_string())

if __name__ == "__main__":
    main()
