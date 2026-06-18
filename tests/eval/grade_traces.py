import os
import sys
import json
import yaml
import datetime
from pathlib import Path

# Reconfigure stdout for UTF-8 to handle unicode symbols and emojis
sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

def compile_custom_function(source: str, metric_name: str):
    """Compiles a custom_function source string into a local Python callable."""
    namespace = {}
    try:
        exec(compile(source, f"<custom_metric:{metric_name}>", "exec"), namespace)
    except Exception as e:
        print(f"Failed to compile custom_function for metric '{metric_name}': {e}")
        sys.exit(1)
    evaluate_fn = namespace.get("evaluate")
    if not evaluate_fn or not callable(evaluate_fn):
        print(f"Custom metric '{metric_name}' must define a callable named 'evaluate(instance)'.")
        sys.exit(1)
    return evaluate_fn

def print_table(title, headers, rows):
    """Prints a structured text table using pure Python formatting."""
    print(f"\n=== {title} ===")
    if not rows:
        print("No data available.")
        return
        
    # Calculate column widths
    col_widths = [len(h) for h in headers]
    for row in rows:
        for i, val in enumerate(row):
            # Clean newlines from values for clean table display
            clean_val = str(val).replace('\n', ' ')
            col_widths[i] = max(col_widths[i], len(clean_val))
            
    # Print headers
    header_line = " | ".join(f"{headers[i]:<{col_widths[i]}}" for i in range(len(headers)))
    print(header_line)
    print("-" * len(header_line))
    
    # Print rows
    for row in rows:
        clean_row = [str(val).replace('\n', ' ') for val in row]
        print(" | ".join(f"{clean_row[i]:<{col_widths[i]}}" for i in range(len(headers))))
    print()

def main():
    traces_path = PROJECT_ROOT / "artifacts" / "traces" / "generated_traces.json"
    config_path = PROJECT_ROOT / "tests" / "eval" / "eval_config.yaml"
    output_dir = PROJECT_ROOT / "artifacts" / "grade_results"
    
    if not traces_path.exists():
        print(f"Traces file not found at {traces_path}. Please run generate-traces first.")
        sys.exit(1)
        
    if not config_path.exists():
        print(f"Config file not found at {config_path}.")
        sys.exit(1)
        
    # 1. Load config
    print(f"Loading eval configuration from {config_path}...")
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
        
    metrics_to_run = config.get("metrics_to_run", [])
    custom_metrics_list = config.get("custom_metrics", [])
    custom_metrics_pool = {m["name"]: m for m in custom_metrics_list}
    
    # 2. Compile metrics
    compiled_metrics = {}
    for m_name in metrics_to_run:
        if m_name in custom_metrics_pool:
            m_dict = custom_metrics_pool[m_name]
            if "custom_function" in m_dict:
                compiled_metrics[m_name] = compile_custom_function(m_dict["custom_function"], m_name)
            else:
                print(f"Metric '{m_name}' has no custom_function defined.")
        else:
            print(f"Metric '{m_name}' not found in custom_metrics pool.")
            
    # 3. Load traces
    print(f"Loading trace file from {traces_path}...")
    with open(traces_path, "r", encoding="utf-8") as f:
        traces_data = json.load(f)
        
    eval_cases = traces_data.get("eval_cases", [])
    print(f"Loaded {len(eval_cases)} eval cases.")
    
    # 4. Run evaluation
    print("\nRunning local evaluation...")
    results = []
    summary_stats = {m: {"sum": 0.0, "count": 0} for m in compiled_metrics}
    
    for case in eval_cases:
        case_id = case["eval_case_id"]
        agent_data = case["agent_data"]
        
        # Reconstruct the `{prompt}` and `{response}` fields
        prompt_text = ""
        response_text = ""
        
        try:
            prompt_text = agent_data["turns"][0]["events"][0]["content"]["parts"][0]["text"]
        except (IndexError, KeyError):
            pass
            
        try:
            for turn in reversed(agent_data["turns"]):
                for event in reversed(turn["events"]):
                    if event["author"] != "user" and "content" in event and "parts" in event["content"]:
                        for part in reversed(event["content"]["parts"]):
                            if "text" in part and part["text"]:
                                response_text = part["text"]
                                break
                        if response_text:
                            break
                if response_text:
                    break
        except (IndexError, KeyError):
            pass
            
        instance = {
            "prompt": {"role": "user", "parts": [{"text": prompt_text}]},
            "response": {"role": "model", "parts": [{"text": response_text}]},
            "agent_data": agent_data
        }
        
        case_result = {
            "eval_case_id": case_id,
            "overall_eval_metric_results": []
        }
        
        print(f"Evaluating Case: {case_id}")
        for m_name, evaluate_fn in compiled_metrics.items():
            try:
                res = evaluate_fn(instance)
                score = float(res.get("score", 1.0))
                explanation = res.get("explanation", "")
                
                case_result["overall_eval_metric_results"].append({
                    "metric_name": m_name,
                    "score": score,
                    "explanation": explanation,
                    "eval_status": "PASSED" if score >= 3.0 else "FAILED"
                })
                
                summary_stats[m_name]["sum"] += score
                summary_stats[m_name]["count"] += 1
                print(f"  - {m_name}: {score} - {explanation[:80]}...")
            except Exception as e:
                print(f"  - Failed to evaluate metric {m_name}: {e}")
                case_result["overall_eval_metric_results"].append({
                    "metric_name": m_name,
                    "score": 1.0,
                    "explanation": f"Evaluation error: {e}",
                    "eval_status": "FAILED"
                })
                
        results.append(case_result)
        
    # 5. Build summary metrics dict
    summary_metrics = []
    summary_rows = []
    for m_name, stats in summary_stats.items():
        mean = stats["sum"] / stats["count"] if stats["count"] > 0 else 0.0
        summary_metrics.append({
            "metric_name": m_name,
            "mean": mean,
            "count": stats["count"]
        })
        summary_rows.append([m_name, "mean", f"{mean:.4f}"])
        summary_rows.append(["", "count", str(stats["count"])])
        
    # 6. Format and Print Summary Table
    print_table("Evaluation Summary", ["Metric Name", "Property", "Value"], summary_rows)
    
    # 7. Print Per-Case Explanations Table
    details_rows = []
    for r in results:
        case_id = r["eval_case_id"]
        first_row = True
        for m_res in r["overall_eval_metric_results"]:
            details_rows.append([
                case_id if first_row else "",
                m_res["metric_name"],
                str(m_res["score"]),
                m_res["explanation"]
            ])
            first_row = False
            
    print_table("Per-Case Metric Grades & Explanations", ["Case ID", "Metric Name", "Score", "Explanation"], details_rows)
    
    # 8. Save artifacts
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = output_dir / f"results_{timestamp}.json"
    html_path = output_dir / f"results_{timestamp}.html"
    
    dumpable = {
        "summary_metrics": summary_metrics,
        "eval_cases": results
    }
    
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(dumpable, f, indent=2, ensure_ascii=False)
    print(f"Saved full results to {json_path}")
    
    # Write a simple HTML representation of the summary
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Evaluation Results - {timestamp}</title>
        <style>
            body {{ font-family: sans-serif; margin: 40px; background-color: #f7f9fa; }}
            h1, h2 {{ color: #1a73e8; }}
            table {{ border-collapse: collapse; width: 100%; margin-bottom: 30px; background-color: white; }}
            th, td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
            th {{ background-color: #1a73e8; color: white; }}
            tr:nth-child(even) {{ background-color: #f2f2f2; }}
            .score {{ font-weight: bold; text-align: center; }}
        </style>
    </head>
    <body>
        <h1>Evaluation Report - {timestamp}</h1>
        <h2>Summary</h2>
        <table>
            <tr><th>Metric Name</th><th>Property</th><th>Value</th></tr>
    """
    for sm in summary_metrics:
        html_content += f"<tr><td>{sm['metric_name']}</td><td>mean</td><td>{sm['mean']:.4f}</td></tr>"
        html_content += f"<tr><td></td><td>count</td><td>{sm['count']}</td></tr>"
        
    html_content += """
        </table>
        <h2>Detailed Case Results</h2>
        <table>
            <tr><th>Case ID</th><th>Metric Name</th><th>Score</th><th>Explanation</th></tr>
    """
    for r in results:
        case_id = r["eval_case_id"]
        for m_res in r["overall_eval_metric_results"]:
            html_content += f"<tr><td>{case_id}</td><td>{m_res['metric_name']}</td><td class='score'>{m_res['score']}</td><td>{m_res['explanation']}</td></tr>"
            
    html_content += """
        </table>
    </body>
    </html>
    """
    
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_content)
    print(f"Saved HTML report to {html_path}")

if __name__ == "__main__":
    main()
