import pandas as pd
import numpy as np

def generate_insights(df: pd.DataFrame) -> list:
    """
    Scans the dataset and dynamically generates a list of clear, human-readable insights.
    Returns a list of dictionaries with 'type' (info, success, warning) and 'text' keys.
    """
    insights = []
    rows, cols = df.shape
    if rows == 0:
        return [{"type": "warning", "text": "The dataset is empty. Please upload a file with data."}]

    # --- 1. Dataset Scale Insight ---
    size_rating = "large" if rows > 10000 else "medium" if rows > 1000 else "small"
    insights.append({
        "type": "info",
        "title": "Dataset Volume",
        "text": f"The platform is analyzing a {size_rating} dataset with {rows:,} records across {cols} columns, totaling {rows * cols:,} data cells."
    })

    # --- 2. Data Completeness & Missing Values Insight ---
    missing_elements = int(df.isnull().sum().sum())
    total_elements = rows * cols
    completeness_pct = round(((total_elements - missing_elements) / total_elements) * 100, 2) if total_elements > 0 else 0

    if missing_elements > 0:
        # Find the column with the most missing values
        null_counts = df.isnull().sum()
        max_null_col = null_counts.idxmax()
        max_null_count = int(null_counts.max())
        max_null_pct = round((max_null_count / rows) * 100, 2)
        
        insights.append({
            "type": "warning",
            "title": "Missing Values Warning",
            "text": f"Overall data completeness is {completeness_pct}%. Column '{max_null_col}' has the most missing values: {max_null_count:,} blank cells ({max_null_pct}% missing)."
        })
    else:
        insights.append({
            "type": "success",
            "title": "Perfect Completeness",
            "text": "Excellent! The dataset has 100% completeness with zero missing values detected across all columns."
        })

    # --- 3. Duplicate Rows Insight ---
    duplicates = int(df.duplicated().sum())
    if duplicates > 0:
        dup_pct = round((duplicates / rows) * 100, 2)
        insights.append({
            "type": "warning",
            "title": "Duplicate Records",
            "text": f"Detected {duplicates:,} fully duplicated rows, making up {dup_pct}% of the dataset. Consider cleaning these to avoid skewed analyses."
        })
    else:
        insights.append({
            "type": "success",
            "title": "Unique Records",
            "text": "Data integrity check: No duplicate records were found. Every row in this dataset represents a unique entry."
        })

    # --- 4. Categorical Dominance / Concentration Insight ---
    categorical_cols = df.select_dtypes(exclude=[np.number]).columns
    dominance_found = False
    for col in categorical_cols:
        # Avoid checking if it has too many unique values (like IDs)
        n_unique = df[col].nunique()
        if 1 < n_unique <= 20:
            counts = df[col].value_counts()
            top_cat = counts.index[0]
            top_count = int(counts.iloc[0])
            top_pct = round((top_count / rows) * 100, 2)
            
            if top_pct >= 35:
                insights.append({
                    "type": "info",
                    "title": "Category Dominance",
                    "text": f"In column '{col}', the category '{top_cat}' is highly dominant, representing {top_pct}% of all records ({top_count:,} occurrences)."
                })
                dominance_found = True
                break # Only need one dominance insight to avoid cluttering
                
    if not dominance_found and len(categorical_cols) > 0:
        # General categorical info
        col_to_show = categorical_cols[0]
        n_unique = df[col_to_show].nunique()
        insights.append({
            "type": "info",
            "title": "Category Diversity",
            "text": f"Column '{col_to_show}' has {n_unique} unique classes, providing a good categorical breakdown for segmentation."
        })

    # --- 5. Numeric Outliers / Anomalies Insight ---
    numeric_cols = df.select_dtypes(include=[np.number]).columns
    anomalies_found = False
    max_anomaly_pct = 0
    max_anomaly_col = ""
    total_anomalies_count = 0
    
    for col in numeric_cols:
        col_series = df[col].dropna()
        if len(col_series) < 5:
            continue
        q1 = col_series.quantile(0.25)
        q3 = col_series.quantile(0.75)
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        outliers = col_series[(col_series < lower) | (col_series > upper)]
        
        if len(outliers) > 0:
            pct = (len(outliers) / len(col_series)) * 100
            total_anomalies_count += len(outliers)
            if pct > max_anomaly_pct:
                max_anomaly_pct = pct
                max_anomaly_col = col
                
    if total_anomalies_count > 0:
        insights.append({
            "type": "warning",
            "title": "Statistical Anomalies",
            "text": f"Found {total_anomalies_count:,} statistical outliers across numerical fields. Column '{max_anomaly_col}' exhibits the highest outlier density at {max_anomaly_pct:.1f}%."
        })
        anomalies_found = True
    else:
        insights.append({
            "type": "success",
            "title": "Outlier Verification",
            "text": "Outlier scan complete: All numerical values fall within typical statistical bounds (no statistical anomalies detected)."
        })

    # --- 6. Strong Correlation Insight ---
    if len(numeric_cols) >= 2:
        corr_matrix = df[numeric_cols].corr().abs()
        # Get upper triangle to avoid duplicates and self-correlations
        upper_tri = corr_matrix.where(np.triu(np.ones(corr_matrix.shape), k=1).astype(bool))
        
        # Find maximum correlation
        if not upper_tri.empty and not upper_tri.isnull().all().all():
            max_corr = upper_tri.max().max()
            if max_corr > 0.6:
                # Find the columns
                cols_idx = np.where(upper_tri == max_corr)
                col1 = upper_tri.columns[cols_idx[1][0]]
                col2 = upper_tri.index[cols_idx[0][0]]
                
                # Check actual direction of correlation
                actual_corr = df[col1].corr(df[col2])
                direction = "positive" if actual_corr > 0 else "negative"
                
                insights.append({
                    "type": "info",
                    "title": "Strong Correlation",
                    "text": f"A strong {direction} relationship (r = {actual_corr:.2f}) was detected between '{col1}' and '{col2}', showing they follow a similar trend."
                })
            else:
                insights.append({
                    "type": "info",
                    "title": "Independent Variables",
                    "text": "Correlation scan: Numerical columns show weak relationships (all correlation coefficients are below 0.60), suggesting they represent independent dimensions."
                })
                
    # --- 7. Temporal Trend Insight (if datetime columns exist) ---
    datetime_cols = []
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            datetime_cols.append(col)
        else:
            try:
                non_nulls = df[col].dropna()
                if not non_nulls.empty and isinstance(non_nulls.iloc[0], str) and len(non_nulls.iloc[0]) >= 8:
                    pd.to_datetime(non_nulls.iloc[:5], errors='raise')
                    datetime_cols.append(col)
            except Exception:
                pass
                
    if datetime_cols and len(numeric_cols) > 0:
        date_col = datetime_cols[0]
        num_col = numeric_cols[0]
        
        df_temp = df[[date_col, num_col]].dropna().copy()
        try:
            df_temp[date_col] = pd.to_datetime(df_temp[date_col])
            df_temp = df_temp.sort_values(by=date_col)
            
            # Simple regression slope using ordinal dates
            x = df_temp[date_col].map(pd.Timestamp.toordinal)
            y = df_temp[num_col]
            
            if len(x) > 5:
                slope = np.polyfit(x, y, 1)[0]
                pct_change = 0
                if y.iloc[0] != 0:
                    pct_change = ((y.iloc[-1] - y.iloc[0]) / abs(y.iloc[0])) * 100
                
                trend_direction = "increase" if slope > 0 else "decrease"
                change_sign = "+" if pct_change > 0 else ""
                
                insights.append({
                    "type": "info",
                    "title": "Temporal Trend Detected",
                    "text": f"Time-series trend analysis shows a general {trend_direction} in '{num_col}' over the timeline. The net change from start to end is {change_sign}{pct_change:.1f}%."
                })
        except Exception:
            pass

    # Pad insights to ensure we return at least 5
    while len(insights) < 5:
        insights.append({
            "type": "info",
            "title": "General Metric",
            "text": "Data profiling successfully executed. Use the Query Engine below to perform custom filters and calculations on the dataset."
        })

    return insights
