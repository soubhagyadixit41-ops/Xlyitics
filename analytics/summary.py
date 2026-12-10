import os
import pandas as pd
import numpy as np

def load_dataframe(file_path: str) -> pd.DataFrame:
    """
    Safely load a CSV or Excel file into a Pandas DataFrame.
    """
    _, ext = os.path.splitext(file_path.lower())
    if ext == '.csv':
        # Try loading with standard UTF-8 first, fallback to cp1252/latin1 if it fails
        try:
            return pd.read_csv(file_path, encoding='utf-8')
        except UnicodeDecodeError:
            return pd.read_csv(file_path, encoding='latin1')
    elif ext in ['.xlsx', '.xls']:
        return pd.read_excel(file_path, engine='openpyxl')
    else:
        raise ValueError(f"Unsupported file format: {ext}. Only CSV and Excel (.xlsx) are supported.")

def get_dataset_summary(df: pd.DataFrame) -> dict:
    """
    Generate high-level dataset metrics.
    """
    rows, cols = df.shape
    missing_elements = int(df.isnull().sum().sum())
    total_elements = rows * cols
    missing_pct = round((missing_elements / total_elements) * 100, 2) if total_elements > 0 else 0
    duplicates = int(df.duplicated().sum())

    # Format memory usage
    memory_bytes = df.memory_usage(deep=True).sum()
    if memory_bytes < 1024:
        memory_str = f"{memory_bytes} B"
    elif memory_bytes < 1024 * 1024:
        memory_str = f"{round(memory_bytes / 1024, 2)} KB"
    else:
        memory_str = f"{round(memory_bytes / (1024 * 1024), 2)} MB"

    # Analyze column details
    columns_info = []
    for col in df.columns:
        null_count = int(df[col].isnull().sum())
        null_pct = round((null_count / rows) * 100, 2) if rows > 0 else 0
        
        # Deduce data type
        dtype = str(df[col].dtype)
        if pd.api.types.is_numeric_dtype(df[col]):
            type_label = "Numerical"
        elif pd.api.types.is_datetime64_any_dtype(df[col]):
            type_label = "Datetime"
        else:
            # Check if it can be parsed as a datetime
            try:
                # Only check if it's string type and has some values
                non_nulls = df[col].dropna()
                if not non_nulls.empty and isinstance(non_nulls.iloc[0], str) and len(non_nulls.iloc[0]) >= 8:
                    pd.to_datetime(non_nulls.iloc[:5], errors='raise')
                    type_label = "Datetime"
                else:
                    type_label = "Categorical"
            except (ValueError, TypeError, OverflowError):
                type_label = "Categorical"

        columns_info.append({
            "name": str(col),
            "type": type_label,
            "raw_type": dtype,
            "missing_count": null_count,
            "missing_pct": null_pct,
            "unique_count": int(df[col].nunique())
        })

    return {
        "rows": rows,
        "columns_count": cols,
        "missing_values": missing_elements,
        "missing_pct": missing_pct,
        "duplicates": duplicates,
        "memory_usage": memory_str,
        "columns": columns_info
    }
