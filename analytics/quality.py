import pandas as pd
import numpy as np

def get_data_quality(df: pd.DataFrame) -> dict:
    """
    Perform a data quality assessment on the DataFrame.
    """
    rows, cols = df.shape
    if rows == 0:
        return {
            "quality_score": 100,
            "completeness_score": 100,
            "duplication_pct": 0,
            "columns": {},
            "anomalies": {},
            "warnings": ["Dataset is empty."]
        }

    # 1. Completeness Analysis
    total_cells = rows * cols
    missing_cells = int(df.isnull().sum().sum())
    completeness_score = round(((total_cells - missing_cells) / total_cells) * 100, 2) if total_cells > 0 else 0

    # 2. Duplication Analysis
    duplicate_rows = int(df.duplicated().sum())
    duplication_pct = round((duplicate_rows / rows) * 100, 2)

    # 3. Column-wise details
    columns_report = {}
    warnings = []
    
    for col in df.columns:
        null_count = int(df[col].isnull().sum())
        completeness = round(((rows - null_count) / rows) * 100, 2)
        unique_vals = int(df[col].nunique())
        
        # Check uniqueness rating
        uniqueness_pct = round((unique_vals / rows) * 100, 2)
        
        columns_report[col] = {
            "completeness_pct": completeness,
            "null_count": null_count,
            "unique_values": unique_vals,
            "uniqueness_pct": uniqueness_pct
        }

        # Add warnings for low quality
        if completeness < 80:
            warnings.append(f"Column '{col}' is missing {100 - completeness:.1f}% of its values.")
        if unique_vals == 1:
            warnings.append(f"Column '{col}' has only one unique value and contains no useful information.")
        if unique_vals == rows and rows > 10 and pd.api.types.is_numeric_dtype(df[col]):
            # Possible ID column
            pass

    # 4. Outlier/Anomaly Detection (IQR Method)
    anomalies_report = {}
    total_anomalies = 0
    numeric_cols = df.select_dtypes(include=[np.number]).columns
    
    for col in numeric_cols:
        col_series = df[col].dropna()
        if len(col_series) < 5:
            continue
            
        q1 = col_series.quantile(0.25)
        q3 = col_series.quantile(0.75)
        iqr = q3 - q1
        
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr
        
        outliers = col_series[(col_series < lower_bound) | (col_series > upper_bound)]
        outliers_count = len(outliers)
        
        if outliers_count > 0:
            total_anomalies += outliers_count
            anomalies_report[col] = {
                "count": outliers_count,
                "percentage": round((outliers_count / len(col_series)) * 100, 2),
                "lower_bound": float(lower_bound),
                "upper_bound": float(upper_bound),
                "max_outlier": float(outliers.max()),
                "min_outlier": float(outliers.min())
            }

    if duplicate_rows > 0:
        warnings.append(f"Found {duplicate_rows} duplicate rows ({duplication_pct}% of the dataset).")
    if total_anomalies > 0:
        warnings.append(f"Detected {total_anomalies} statistical outlier(s) across numerical column(s).")

    # Calculate overall quality score:
    # Weighted formula: 60% completeness, 25% duplication check, 15% clean (no anomalies/warnings)
    # Deduct score for warnings
    warning_penalty = min(len(warnings) * 5, 20)
    duplication_penalty = min(duplication_pct, 20)
    completeness_contrib = completeness_score * 0.6
    quality_score = max(0, round((completeness_contrib + (100 - duplication_penalty) * 0.25 + 15) - warning_penalty, 2))

    # Calculate basic statistical summary for numerical fields (mean, median, std, min, max, quartiles)
    stats_summary = {}
    for col in numeric_cols:
        desc = df[col].describe()
        stats_summary[col] = {
            "mean": float(desc['mean']) if not pd.isna(desc['mean']) else 0.0,
            "std": float(desc['std']) if not pd.isna(desc['std']) else 0.0,
            "min": float(desc['min']) if not pd.isna(desc['min']) else 0.0,
            "q25": float(desc['25%']) if not pd.isna(desc['25%']) else 0.0,
            "median": float(desc['50%']) if not pd.isna(desc['50%']) else 0.0,
            "q75": float(desc['75%']) if not pd.isna(desc['75%']) else 0.0,
            "max": float(desc['max']) if not pd.isna(desc['max']) else 0.0
        }

    return {
        "quality_score": quality_score,
        "completeness_score": completeness_score,
        "duplicate_rows": duplicate_rows,
        "duplication_pct": duplication_pct,
        "columns": columns_report,
        "anomalies": anomalies_report,
        "warnings": warnings,
        "stats": stats_summary
    }
