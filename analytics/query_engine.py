import re
import pandas as pd
import numpy as np
from typing import Tuple, List, Optional, Dict, Any

def clean_query(query: str) -> str:
    """
    Clean the query string by lowercasing and removing special characters.
    """
    return re.sub(r'[^\w\s]', '', query.lower().strip())

def find_best_column_match(query_words: List[str], df_columns: List[str], col_types: Dict[str, str]) -> Dict[str, Optional[str]]:
    """
    Match words in the query string to DataFrame columns.
    Returns a dictionary mapping type of column (numeric, categorical, datetime) to matched column name.
    """
    matched_numeric = None
    matched_categorical = None
    matched_datetime = None

    best_num_score = 0
    best_cat_score = 0
    best_dt_score = 0

    for col in df_columns:
        col_lower = col.lower()
        col_type = col_types.get(col, "Categorical")
        
        # Split column name into words
        col_words = re.findall(r'[a-zA-Z0-9]+', col_lower)
        
        # Calculate overlap score
        score = 0
        for cw in col_words:
            # Direct match
            if cw in query_words:
                score += 3
            # Substring match
            else:
                for qw in query_words:
                    if len(cw) > 3 and len(qw) > 3:
                        if cw in qw or qw in cw:
                            score += 1
                            
        if score == 0:
            continue
            
        if col_type == "Numerical":
            if score > best_num_score:
                best_num_score = score
                matched_numeric = col
        elif col_type == "Datetime":
            if score > best_dt_score:
                best_dt_score = score
                matched_datetime = col
        else: # Categorical / Text
            if score > best_cat_score:
                best_cat_score = score
                matched_categorical = col

    # Fallbacks if no match is found
    # If no numeric column matched, pick the first numeric column in the dataframe
    all_numeric = [c for c, t in col_types.items() if t == "Numerical"]
    if not matched_numeric and all_numeric:
        matched_numeric = all_numeric[0]

    all_categorical = [c for c, t in col_types.items() if t == "Categorical"]
    if not matched_categorical and all_categorical:
        matched_categorical = all_categorical[0]

    all_datetime = [c for c, t in col_types.items() if t == "Datetime"]
    if not matched_datetime and all_datetime:
        matched_datetime = all_datetime[0]

    return {
        "numeric": matched_numeric,
        "categorical": matched_categorical,
        "datetime": matched_datetime
    }

def execute_nl_query(df: pd.DataFrame, query_str: str) -> Dict[str, Any]:
    """
    Parse a natural language query and execute the corresponding Pandas operations.
    Returns a result dict containing success status, summary string, columns, and data rows.
    """
    try:
        if df.empty:
            return {
                "success": False,
                "summary": "Dataset is empty.",
                "columns": [],
                "data": []
            }

        # 1. Gather column type information
        col_types = {}
        for col in df.columns:
            if pd.api.types.is_numeric_dtype(df[col]):
                col_types[col] = "Numerical"
            elif pd.api.types.is_datetime64_any_dtype(df[col]):
                col_types[col] = "Datetime"
            else:
                col_types[col] = "Categorical"

        query_clean = clean_query(query_str)
        query_words = query_clean.split()
        
        # 2. Extract column matches
        matches = find_best_column_match(query_words, list(df.columns), col_types)
        num_col = matches["numeric"]
        cat_col = matches["categorical"]
        dt_col = matches["datetime"]

        # 3. Detect intent (Groupby, Sort/Top, Aggregation, Value Counts)
        # Check for groupby keywords: "by", "grouped by", "per", "across"
        is_groupby = any(word in query_words for word in ["by", "per", "across"])
        
        # Check for aggregate operations
        is_sum = any(word in query_words for word in ["total", "sum", "combined", "add"])
        is_avg = any(word in query_words for word in ["average", "avg", "mean"])
        is_max = any(word in query_words for word in ["highest", "max", "maximum", "best", "top", "greatest"])
        is_min = any(word in query_words for word in ["lowest", "min", "minimum", "worst", "bottom", "least"])
        
        # Check for top N / head
        # Match pattern "top 5" or "top five"
        top_n = 5
        num_match = re.search(r'(top|bottom|first|last)\s+(\d+)', query_clean)
        if num_match:
            top_n = int(num_match.group(2))
        elif "top" in query_words or "highest" in query_words:
            # Default top count
            top_n = 5

        # 4. Route and execute
        
        # --- SCENARIO A: Groupby Aggregation (e.g., "average revenue by region") ---
        if is_groupby and cat_col and num_col:
            # Determine operation
            if is_avg:
                res = df.groupby(cat_col)[num_col].mean().reset_index()
                op = "Average"
            elif is_max:
                res = df.groupby(cat_col)[num_col].max().reset_index()
                op = "Maximum"
            elif is_min:
                res = df.groupby(cat_col)[num_col].min().reset_index()
                op = "Minimum"
            else: # Default to sum
                res = df.groupby(cat_col)[num_col].sum().reset_index()
                op = "Total"
            
            # Sort results descending by numeric column
            res = res.sort_values(by=num_col, ascending=False).head(10)
            
            summary = f"Calculated the {op.lower()} of '{num_col}' grouped by '{cat_col}'. showing top records."
            
            # Format numeric columns for presentation
            res_display = res.copy()
            res_display[num_col] = res_display[num_col].round(2)
            
            return {
                "success": True,
                "summary": summary,
                "columns": list(res_display.columns),
                "data": res_display.to_dict(orient="records")
            }

        # --- SCENARIO B: Top/Bottom Sorting (e.g., "highest selling product", "top 5 category") ---
        elif (is_max or is_min or "top" in query_words or "highest" in query_words) and (num_col or cat_col):
            # If query is like "top 5 product" and product is categorical, do value counts
            if "top" in query_words and cat_col and not num_col:
                res = df[cat_col].value_counts().reset_index().head(top_n)
                res.columns = [cat_col, "Count"]
                summary = f"Top {top_n} most frequent items in column '{cat_col}'."
                return {
                    "success": True,
                    "summary": summary,
                    "columns": list(res.columns),
                    "data": res.to_dict(orient="records")
                }
            
            # If sorting numerical column
            elif num_col:
                ascending = is_min or "bottom" in query_words
                # Find representative text column (like name/ID) to show alongside numerical values
                text_cols = [c for c, t in col_types.items() if t == "Categorical" and c != num_col]
                display_cols = [text_cols[0]] if text_cols else []
                display_cols.append(num_col)
                
                res = df.sort_values(by=num_col, ascending=ascending).head(top_n)[display_cols]
                extreme_word = "lowest" if ascending else "highest"
                summary = f"Displayed the top {top_n} {extreme_word} records based on column '{num_col}'."
                
                res_display = res.copy()
                res_display[num_col] = res_display[num_col].round(2)
                
                return {
                    "success": True,
                    "summary": summary,
                    "columns": list(res_display.columns),
                    "data": res_display.to_dict(orient="records")
                }

        # --- SCENARIO C: Simple Aggregation (e.g., "total sales", "average revenue") ---
        elif (is_sum or is_avg or is_max or is_min) and num_col:
            val = 0.0
            op = ""
            if is_sum:
                val = df[num_col].sum()
                op = "Sum"
            elif is_avg:
                val = df[num_col].mean()
                op = "Average"
            elif is_max:
                val = df[num_col].max()
                op = "Maximum"
            elif is_min:
                val = df[num_col].min()
                op = "Minimum"
                
            summary = f"The calculated {op.lower()} of '{num_col}' is {val:,.2f}."
            res_df = pd.DataFrame([{"Metric": f"{op} of {num_col}", "Value": round(val, 2)}])
            
            return {
                "success": True,
                "summary": summary,
                "columns": list(res_df.columns),
                "data": res_df.to_dict(orient="records")
            }

        # --- SCENARIO D: Value Counts (e.g., "distribution of category", "list of regions") ---
        elif cat_col and any(w in query_words for w in ["distribution", "count", "frequency", "categories", "list"]):
            res = df[cat_col].value_counts().head(10).reset_index()
            res.columns = [cat_col, "Count"]
            summary = f"Frequencies for the top categories in '{cat_col}'."
            return {
                "success": True,
                "summary": summary,
                "columns": list(res.columns),
                "data": res.to_dict(orient="records")
            }

        # --- DEFAULT SCENARIO: Generic Search / Column filter (e.g., show matching columns) ---
        else:
            # Let's return the first few rows of the main numerical and categorical columns
            cols_to_show = []
            if cat_col: cols_to_show.append(cat_col)
            if num_col: cols_to_show.append(num_col)
            if dt_col: cols_to_show.append(dt_col)
            
            if not cols_to_show:
                cols_to_show = list(df.columns[:3])
                
            res = df[cols_to_show].head(5)
            summary = f"I couldn't specify a precise mathematical query. Here is a preview of the relevant columns: {', '.join([f'`{c}`' for c in cols_to_show])}."
            return {
                "success": True,
                "summary": summary,
                "columns": list(res.columns),
                "data": res.to_dict(orient="records")
            }

    except Exception as e:
        return {
            "success": False,
            "summary": f"Query execution failed: {str(e)}",
            "columns": [],
            "data": []
        }
