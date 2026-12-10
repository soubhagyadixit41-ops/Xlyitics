import os
import pandas as pd
import numpy as np
import json
from datetime import datetime, timedelta

from analytics.summary import load_dataframe, get_dataset_summary
from analytics.quality import get_data_quality
from analytics.charts import generate_auto_charts
from analytics.insights import generate_insights
from analytics.llm_assistant import build_dataset_context

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")

def create_mock_dataset() -> str:
    """
    Generate a mock CSV dataset for testing and verification.
    Contains datetime, category, numerical data with missing fields and outliers.
    """
    np.random.seed(42)
    rows = 150
    
    # Timeline
    start_date = datetime(2026, 1, 1)
    dates = [start_date + timedelta(days=int(i)) for i in range(rows)]
    
    # Categories
    categories = np.random.choice(["Electronics", "Clothing", "Furniture", "Books"], size=rows, p=[0.4, 0.3, 0.2, 0.1])
    
    # Numerical fields with relationship (Profit = Sales * 0.3 + noise)
    sales = np.random.normal(loc=500, scale=150, size=rows)
    sales = np.clip(sales, 50, 1500) # prevent negative sales
    
    # Inject outliers
    sales[12] = 4500.0
    sales[45] = 3800.0
    sales[98] = 5.0 # extreme low
    
    profit = sales * 0.3 + np.random.normal(loc=0, scale=20, size=rows)
    
    df = pd.DataFrame({
        "Date": dates,
        "Department": categories,
        "Sales_Revenue": sales,
        "Net_Profit": profit
    })
    
    # Inject nulls (missing values)
    df.loc[10:15, "Sales_Revenue"] = np.nan
    df.loc[25:35, "Net_Profit"] = np.nan
    
    # Ensure uploads folder exists
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    test_path = os.path.join(UPLOAD_DIR, "test_mock_data.csv")
    df.to_csv(test_path, index=False)
    print(f"Mock dataset written to {test_path}")
    return test_path

def test_pipeline():
    print("=== STARTING ANALYTICS PIPELINE VERIFICATION ===")
    
    # 1. Create mock data
    file_path = create_mock_dataset()
    
    # 2. Test Loader
    print("\n1. Testing loader module...")
    df = load_dataframe(file_path)
    assert not df.empty, "DataFrame should not be empty"
    assert len(df) == 150, f"Expected 150 rows, got {len(df)}"
    print("[OK] DataFrame loaded successfully.")

    # 3. Test Summary Module
    print("\n2. Testing summary module...")
    summary = get_dataset_summary(df)
    assert summary["rows"] == 150
    assert summary["columns_count"] == 4
    assert len(summary["columns"]) == 4
    print(f"[OK] Rows count: {summary['rows']}, Columns count: {summary['columns_count']}")
    print(f"[OK] Memory usage: {summary['memory_usage']}")

    # 4. Test Quality Module
    print("\n3. Testing quality module...")
    quality = get_data_quality(df)
    assert "quality_score" in quality
    assert quality["completeness_score"] < 100 # because of injected nulls
    assert "Sales_Revenue" in quality["anomalies"]
    print(f"[OK] Quality Score: {quality['quality_score']}%")
    print(f"[OK] Completeness Score: {quality['completeness_score']}%")
    print(f"[OK] Anomalies detected in Sales_Revenue: {quality['anomalies']['Sales_Revenue']['count']} outliers")
    print(f"[OK] Stats Mean for Sales_Revenue: {quality['stats']['Sales_Revenue']['mean']:.2f}")

    # 5. Test Charts Module
    print("\n4. Testing charts module...")
    charts = generate_auto_charts(df)
    assert "time_series" in charts, "Missing time series chart"
    assert "numeric_distribution" in charts, "Missing histogram chart"
    assert "categorical_frequency" in charts, "Missing bar chart"
    assert "correlation_heatmap" in charts, "Missing heatmap chart"
    assert "anomaly_scatter" in charts, "Missing anomaly scatter chart"
    print(f"[OK] Auto-generated {len(charts)} interactive Plotly charts.")
    
    # Verify they parse as valid JSON
    for name, chart_json in charts.items():
        parsed = json.loads(chart_json)
        assert "data" in parsed and "layout" in parsed
    print("[OK] Verified Plotly JSON structure compatibility.")

    # 6. Test Insights Module
    print("\n5. Testing insights module...")
    insights = generate_insights(df)
    assert len(insights) >= 5, f"Expected at least 5 insights, got {len(insights)}"
    for ins in insights:
        assert "type" in ins and "text" in ins and "title" in ins
        print(f"  [{ins['type'].upper()}] {ins['title']}: {ins['text']}")
    print("[OK] Insight generation completed with >= 5 reports.")

    # 7. Test Dataset Context Generation
    print("\n6. Testing AI dataset context builder...")
    dataset_context = build_dataset_context(df)
    assert dataset_context["dataset_overview"]["rows"] == 150
    assert dataset_context["dataset_overview"]["columns"] == 4
    assert "Sales_Revenue" in dataset_context["dataset_overview"]["column_names"]
    assert "descriptive_statistics" in dataset_context
    assert "correlations" in dataset_context
    assert "outliers" in dataset_context
    assert "insights" in dataset_context
    assert "chart_findings" in dataset_context
    print(f"[OK] Dataset context includes {len(dataset_context['dataset_overview']['column_names'])} columns.")
    print(f"[OK] Correlation findings: {dataset_context['correlations']}")
    print(f"[OK] Outlier columns: {list(dataset_context['outliers'].keys())}")
    print("[OK] Dataset context generation passed.")

    # Cleanup mock data
    if os.path.exists(file_path):
        os.remove(file_path)
        print("\n[OK] Cleaned up test mock file.")
        
    print("\n=== ALL PIPELINE MODULES VERIFIED SUCCESSFULLY ===")

if __name__ == "__main__":
    test_pipeline()
