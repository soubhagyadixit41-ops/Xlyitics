import base64
import json
import pandas as pd
import numpy as np
import plotly.express as px
from plotly.utils import PlotlyJSONEncoder

def _decode_plotly_binary_array(array_spec: dict):
    """
    Convert Plotly's compact binary JSON array representation into a plain list
    so older Plotly.js clients can render traces reliably.
    """
    dtype = array_spec.get("dtype")
    bdata = array_spec.get("bdata")
    if not dtype or not bdata:
        return array_spec

    decoded = base64.b64decode(bdata)
    array = np.frombuffer(decoded, dtype=np.dtype(dtype))

    shape = array_spec.get("shape")
    if shape:
        dims = tuple(int(part.strip()) for part in str(shape).split(","))
        array = array.reshape(dims)

    return array.tolist()

def _normalize_plotly_payload(value):
    if isinstance(value, dict):
        if "dtype" in value and "bdata" in value:
            return _decode_plotly_binary_array(value)
        return {key: _normalize_plotly_payload(item) for key, item in value.items()}

    if isinstance(value, list):
        return [_normalize_plotly_payload(item) for item in value]

    return value

def _serialize_figure(fig) -> str:
    figure_dict = fig.to_plotly_json()
    normalized_figure = _normalize_plotly_payload(figure_dict)
    return json.dumps(normalized_figure, cls=PlotlyJSONEncoder)

def generate_auto_charts(df: pd.DataFrame) -> dict:
    """
    Automatically identify column types and generate a set of relevant interactive Plotly charts.
    Returns a dictionary of chart JSON strings.
    """
    charts = {}
    rows, cols = df.shape
    if rows == 0:
        return charts

    # 1. Identify columns by data type
    numeric_cols = []
    categorical_cols = []
    datetime_cols = []

    for col in df.columns:
        # Check if column is numeric
        if pd.api.types.is_numeric_dtype(df[col]):
            numeric_cols.append(col)
        # Check if column is datetime or can be parsed as one
        elif pd.api.types.is_datetime64_any_dtype(df[col]):
            datetime_cols.append(col)
        else:
            # Try parsing a sample to see if it's temporal
            try:
                non_nulls = df[col].dropna()
                if not non_nulls.empty and isinstance(non_nulls.iloc[0], str) and len(non_nulls.iloc[0]) >= 8:
                    pd.to_datetime(non_nulls.iloc[:5], errors='raise')
                    datetime_cols.append(col)
                else:
                    categorical_cols.append(col)
            except (ValueError, TypeError, OverflowError):
                categorical_cols.append(col)

    # Convert datetime columns in dataframe for plotting purposes
    df_plot = df.copy()
    for col in datetime_cols:
        try:
            df_plot[col] = pd.to_datetime(df_plot[col])
        except Exception:
            pass

    # Style templates (Glassmorphism / Premium Slate theme)
    theme_layout = {
        "autosize": True,
        "height": 320,
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"color": "#cbd5e1", "family": "Inter, system-ui, sans-serif"},
        "xaxis": {"gridcolor": "rgba(148, 163, 184, 0.1)", "zerolinecolor": "rgba(148, 163, 184, 0.2)"},
        "yaxis": {"gridcolor": "rgba(148, 163, 184, 0.1)", "zerolinecolor": "rgba(148, 163, 184, 0.2)"},
        "margin": {"t": 40, "b": 20, "l": 20, "r": 20},
        "colorway": ["#6366f1", "#06b6d4", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6"]
    }

    # 2. Generate automatic distribution and frequency charts (limit to top 4)
    chart_count = 0
    
    # Time series line chart (Datetime vs Numerical)
    if datetime_cols and numeric_cols:
        date_col = datetime_cols[0]
        num_col = numeric_cols[0]
        
        # Sort by date
        df_ts = df_plot.sort_values(by=date_col)
        # Resample if too many rows, or aggregate to avoid cluttering
        if len(df_ts) > 500:
            # Simple aggregation by date
            df_ts = df_ts.groupby(df_ts[date_col].dt.date)[num_col].mean().reset_index()
            df_ts.columns = [date_col, num_col]
            
        fig = px.line(
            df_ts, x=date_col, y=num_col,
            title=f"Trend Analysis: {num_col} over Time"
        )
        fig.update_layout(**theme_layout)
        charts["time_series"] = _serialize_figure(fig)
        chart_count += 1

    # Distribution of main numerical column (Histogram)
    if numeric_cols:
        num_col = numeric_cols[0]
        fig = px.histogram(
            df_plot, x=num_col,
            title=f"Distribution of {num_col}",
            marginal="box" # Adds a box plot above the histogram!
        )
        fig.update_layout(**theme_layout)
        charts["numeric_distribution"] = _serialize_figure(fig)
        chart_count += 1

    # Frequency of main categorical column (Bar chart)
    if categorical_cols:
        cat_col = categorical_cols[0]
        counts = df_plot[cat_col].value_counts().head(10).reset_index()
        counts.columns = [cat_col, "count"]
        
        fig = px.bar(
            counts, x=cat_col, y="count",
            title=f"Top Categories in {cat_col}",
            color="count",
            color_continuous_scale="Viridis"
        )
        fig.update_layout(**theme_layout)
        charts["categorical_frequency"] = _serialize_figure(fig)
        chart_count += 1

    # Secondary Numerical Column Box Plot or Categorical Pie Chart
    if len(numeric_cols) > 1 and chart_count < 4:
        num_col2 = numeric_cols[1]
        fig = px.box(
            df_plot, y=num_col2,
            title=f"Outlier Assessment: {num_col2}"
        )
        fig.update_layout(**theme_layout)
        charts["numeric_box"] = _serialize_figure(fig)
        chart_count += 1
    elif len(categorical_cols) > 1 and chart_count < 4:
        cat_col2 = categorical_cols[1]
        counts2 = df_plot[cat_col2].value_counts().head(8).reset_index()
        counts2.columns = [cat_col2, "count"]
        
        fig = px.pie(
            counts2, names=cat_col2, values="count",
            title=f"Distribution of {cat_col2}",
            hole=0.4
        )
        fig.update_layout(**theme_layout)
        charts["categorical_pie"] = _serialize_figure(fig)
        chart_count += 1

    # 3. Correlation Heatmap (Resume-level feature)
    if len(numeric_cols) >= 2:
        # Limit correlation matrix to max 12 columns to keep it legible
        corr_cols = numeric_cols[:12]
        corr_matrix = df_plot[corr_cols].corr()
        
        fig = px.imshow(
            corr_matrix,
            text_auto=".2f",
            aspect="auto",
            title="Correlation Heatmap",
            color_continuous_scale="RdBu",
            zmin=-1.0, zmax=1.0
        )
        fig.update_layout(**theme_layout)
        charts["correlation_heatmap"] = _serialize_figure(fig)

    # 4. Anomaly Highlight Plot (Resume-level feature)
    # Highlight statistical anomalies in a numeric column vs index or secondary numeric column
    if numeric_cols:
        target_col = numeric_cols[0]
        col_series = df_plot[target_col].dropna()
        
        if len(col_series) >= 5:
            q1 = col_series.quantile(0.25)
            q3 = col_series.quantile(0.75)
            iqr = q3 - q1
            lower_bound = q1 - 1.5 * iqr
            upper_bound = q3 + 1.5 * iqr
            
            # Label anomalies
            df_anomaly = df_plot.copy()
            df_anomaly['anomaly_label'] = 'Normal'
            df_anomaly.loc[(df_anomaly[target_col] < lower_bound) | (df_anomaly[target_col] > upper_bound), 'anomaly_label'] = 'Anomaly'
            
            # Select x-axis (use datetime if exists, otherwise index)
            x_col = datetime_cols[0] if datetime_cols else None
            
            if x_col:
                fig = px.scatter(
                    df_anomaly, x=x_col, y=target_col,
                    color='anomaly_label',
                    color_discrete_map={'Normal': '#6366f1', 'Anomaly': '#ef4444'},
                    title=f"Anomaly Detection in {target_col}"
                )
            else:
                # Plot against index
                df_anomaly = df_anomaly.reset_index()
                fig = px.scatter(
                    df_anomaly, x='index', y=target_col,
                    color='anomaly_label',
                    color_discrete_map={'Normal': '#6366f1', 'Anomaly': '#ef4444'},
                    title=f"Anomaly Detection in {target_col}",
                    labels={'index': 'Data Index'}
                )
                
            fig.update_layout(**theme_layout)
            charts["anomaly_scatter"] = _serialize_figure(fig)

    return charts
