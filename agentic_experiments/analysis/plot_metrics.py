import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import os
import argparse
import numpy as np

def setup_plotting():
    sns.set_theme(style="whitegrid", context="paper", font_scale=1.2)
    plt.rcParams['figure.figsize'] = (10, 6)
    plt.rcParams['savefig.dpi'] = 300
    plt.rcParams['savefig.bbox'] = 'tight'

def calculate_derived_metrics(df):
    """Calculate total energy and other derived metrics."""
    # Sum RAPL power packages (if they exist)
    power_cols = [c for c in df.columns if 'energy_power_W' in c]
    if power_cols:
        # Due to how summarize_runs.py works, these columns actually hold TOTAL JOULES
        df['total_energy_J'] = df[power_cols].sum(axis=1)
        # Average Power (W) = Joules / Seconds
        df['total_power_W'] = df['total_energy_J'] / df['duration_s']
        
        # Filter out RAPL integer overflows
        df.loc[df['total_power_W'] > 1000, 'total_power_W'] = np.nan
    
    # Identify standard runs vs batch/scaling runs
    # ONLY 'concurrent' runs are true batch scaling runs. Legacy 'batch' runs were sequential.
    df['is_batch'] = df['run_name'].str.contains('concurrent')
    df['is_legacy_batch'] = df['run_name'].str.contains('batch')

    # Human-friendly labels for the optimization strategy plots.
    # These are only used where the workload column encodes the strategy.
    strategy_label_map = {
        'A1_Baseline': 'Baseline',
        'A1_AppA_QoS': 'QoS',
        'A1_AppC_Align': 'Align',
        'A1_AppAC_Both': 'QoS+Align',
    }
    df['strategy_label'] = df['workload'].map(strategy_label_map).fillna(df['workload'])
    df['strategy_order'] = pd.Categorical(
        df['strategy_label'],
        categories=['Baseline', 'QoS', 'Align', 'QoS+Align'],
        ordered=True,
    )
    
    # Extract concurrency size
    df['concurrency'] = df['run_name'].str.extract(r'concurrent(\d+)').fillna(1).astype(int)
    
    return df

def plot_cstate_residency(df, out_dir):
    """Plot C-state residency across the optimization strategies."""
    std_df = df[~df['is_batch']]
    
    plt.figure(figsize=(10, 6))
    plot_df = std_df.sort_values('strategy_order').copy()
    if 'cstate_POLL_residency_pct' in plot_df.columns and 'cstate_C6_residency_pct' in plot_df.columns:
        bottom = np.zeros(len(plot_df))
        plt.bar(plot_df['strategy_label'], plot_df['cstate_POLL_residency_pct'].fillna(0), bottom=bottom, label='POLL', color='#8c8c8c')
        bottom = bottom + plot_df['cstate_POLL_residency_pct'].fillna(0).to_numpy()
        plt.bar(plot_df['strategy_label'], plot_df['cstate_C6_residency_pct'].fillna(0), bottom=bottom, label='C6', color='#4c72b0')
        plt.legend(loc='upper right')
        plt.ylabel('Share of cpuidle time (%)')
        plt.ylim(0, 100)
        plt.title('POLL vs C6 Residency by Optimization Strategy')
    else:
        sns.barplot(data=plot_df, x='strategy_label', y='cstate_C6_residency_pct', errorbar='sd')
        plt.ylabel('C6 Residency (%)')
        plt.title('C6 State Residency by Optimization Strategy')
    plt.xlabel('Optimization Strategy')
    plt.savefig(os.path.join(out_dir, 'cstate_residency.png'))
    plt.close()

def plot_duration_and_energy(df, out_dir):
    """Plot total duration and energy consumption."""
    std_df = df[~df['is_batch']]
    std_df = std_df.sort_values('strategy_order').copy()
    
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    
    # Duration
    sns.barplot(data=std_df, x='strategy_label', y='duration_s', errorbar='sd', ax=axes[0])
    axes[0].set_title('Total Execution Time')
    axes[0].set_ylabel('Duration (Seconds)')
    axes[0].set_xlabel('Optimization Strategy')
    
    # Energy
    if 'total_energy_J' in std_df.columns:
        sns.barplot(data=std_df, x='strategy_label', y='total_energy_J', errorbar='sd', ax=axes[1])
        axes[1].set_title('Total CPU+DRAM Energy')
        axes[1].set_ylabel('Energy (Joules)')
        axes[1].set_xlabel('Optimization Strategy')
    
    plt.tight_layout()
    plt.savefig(os.path.join(out_dir, 'duration_and_energy.png'))
    plt.close()

def plot_latency_breakdown(df, out_dir):
    """Plot LLM vs Tool time percentage (Stacked Bar)."""
    std_df = df[(~df['is_batch']) & (df['cstate_config'] == 'c6on')].groupby('workload').mean(numeric_only=True).reset_index()
    
    if 'llm_pct_of_active_time' not in std_df.columns or 'tool_pct_of_active_time' not in std_df.columns:
        print("Latency breakdown percentages not found. Skipping.")
        return

    workloads = std_df['workload']
    llm_pct = std_df['llm_pct_of_active_time']
    tool_pct = std_df['tool_pct_of_active_time']
    
    plt.figure(figsize=(10, 6))
    bar_width = 0.6
    
    plt.bar(workloads, llm_pct, width=bar_width, label='LLM Inference', color='skyblue')
    plt.bar(workloads, tool_pct, bottom=llm_pct, width=bar_width, label='Tool Execution', color='lightcoral')
    
    plt.title('Time Breakdown: LLM vs Tool Execution')
    plt.ylabel('Percentage of Active Time (%)')
    plt.xlabel('Workload')
    plt.legend(loc='upper right')
    plt.ylim(0, 100)
    plt.savefig(os.path.join(out_dir, 'latency_breakdown.png'))
    plt.close()

def plot_gpu_and_memory(df, out_dir):
    """Plot GPU Utilization and Peak Memory."""
    std_df = df[~df['is_batch']]
    std_df = std_df.sort_values('strategy_order').copy()
    
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    
    # GPU Util
    sns.barplot(data=std_df, x='strategy_label', y='gpu_util_avg_pct', errorbar='sd', ax=axes[0])
    axes[0].set_title('Average GPU Utilization')
    axes[0].set_ylabel('Utilization (%)')
    axes[0].set_xlabel('Optimization Strategy')
    axes[0].set_ylim(0, 100)
    
    # Memory Peak
    sns.barplot(data=std_df, x='strategy_label', y='mem_used_peak_GB', errorbar='sd', ax=axes[1])
    axes[1].set_title('Peak Memory Usage')
    axes[1].set_ylabel('Memory (GB)')
    axes[1].set_xlabel('Optimization Strategy')
    
    plt.tight_layout()
    plt.savefig(os.path.join(out_dir, 'resource_utilization.png'))
    plt.close()

def plot_scaling_experiments(df, out_dir):
    """Plot scaling results for A1 and A2 batch runs."""
    batch_df = df[(df['is_batch']) & (df['cstate_config'] == 'c6on')].copy()
    if batch_df.empty:
        print("No batch scaling data found. Skipping.")
        return
        
    # Calculate Throughput
    batch_df['throughput_req_s'] = batch_df['concurrency'] / batch_df['duration_s']
    batch_df = batch_df.sort_values('concurrency')
    
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    
    sns.lineplot(data=batch_df, x='concurrency', y='throughput_req_s', marker='o', ax=axes[0], legend=False)
    axes[0].set_title('Throughput Scaling')
    axes[0].set_ylabel('Throughput (Requests / Second)')
    axes[0].set_xlabel('Concurrency')
    axes[0].set_xscale('log', base=2)
    axes[0].set_xticks([1, 2, 4, 8, 16])
    axes[0].set_xticklabels([1, 2, 4, 8, 16])
    
    sns.lineplot(data=batch_df, x='concurrency', y='duration_s', marker='s', ax=axes[1], legend=False)
    axes[1].set_title('Latency Scaling')
    axes[1].set_ylabel('Total Duration (Seconds)')
    axes[1].set_xlabel('Concurrency')
    axes[1].set_xscale('log', base=2)
    axes[1].set_xticks([1, 2, 4, 8, 16])
    axes[1].set_xticklabels([1, 2, 4, 8, 16])
    
    plt.tight_layout()
    plt.savefig(os.path.join(out_dir, 'scaling_experiments.png'))
    plt.close()

def plot_concurrency_power_moat(df, out_dir):
    """Plot the power efficiency and C-state residency as concurrency increases."""
    batch_df = df[(df['is_batch']) & (df['cstate_config'] == 'c6on')].copy()
    if batch_df.empty or 'total_power_W' not in batch_df.columns:
        return

    # Calculate Power Efficiency (Requests per Joule)
    # Total tasks / (Total power * Total duration)
    # Actually, let's just plot average power and C6 residency directly.
    
    batch_df = batch_df.sort_values('concurrency')
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    
    sns.lineplot(data=batch_df, x='concurrency', y='total_power_W', marker='o', ax=axes[0], legend=False)
    axes[0].set_title('Average Power Consumption vs Concurrency')
    axes[0].set_ylabel('Total System Power (W)')
    axes[0].set_xlabel('Concurrency')
    axes[0].set_xscale('log', base=2)
    axes[0].set_xticks([1, 2, 4, 8, 16])
    axes[0].set_xticklabels([1, 2, 4, 8, 16])

    sns.lineplot(data=batch_df, x='concurrency', y='cstate_C6_residency_pct', marker='s', ax=axes[1], legend=False)
    axes[1].set_title('Deep C-State (C6) Residency vs Concurrency')
    axes[1].set_ylabel('C6 Residency (%)')
    axes[1].set_xlabel('Concurrency')
    axes[1].set_xscale('log', base=2)
    axes[1].set_xticks([1, 2, 4, 8, 16])
    axes[1].set_xticklabels([1, 2, 4, 8, 16])
    axes[1].set_ylim(0, 105)

    plt.tight_layout()
    plt.savefig(os.path.join(out_dir, 'concurrency_power_moat.png'))
    plt.close()

def plot_optimizations(df, out_dir):
    """Plot the results of the specific QoS and Alignment engineering optimizations."""
    opt_df = df[df['workload'].str.startswith('A1_')].copy()
    if opt_df.empty:
        return
        
    # We want a bar plot for the 4 approaches.
    # The raw cpuidle snapshots often show a large POLL share for these runs,
    # so we surface both POLL and C6 instead of only C6. That makes it obvious
    # whether the system is actually entering deep idle or just polling.
    fig, axes = plt.subplots(1, 3, figsize=(22, 6))
    
    # Manually patch A1_Baseline power if it was scrubbed due to overflow
    if 'total_power_W' in opt_df.columns:
        baseline_mask = opt_df['workload'] == 'A1_Baseline'
        if opt_df.loc[baseline_mask, 'total_power_W'].isna().any():
            # A1_Baseline and A1_concurrent8 are the exact same workload
            # Use the power from A1_concurrent8 as the valid patch
            concurrent8_mask = (df['workload'] == 'A1') & (df['concurrency'] == 8) & (df['is_batch'])
            if not df[concurrent8_mask].empty:
                valid_power = df.loc[concurrent8_mask, 'total_power_W'].values[0]
                opt_df.loc[baseline_mask, 'total_power_W'] = valid_power
    
    order = ['A1_Baseline', 'A1_AppA_QoS', 'A1_AppC_Align', 'A1_AppAC_Both']
    label_map = {
        'A1_Baseline': 'Baseline',
        'A1_AppA_QoS': 'QoS',
        'A1_AppC_Align': 'Align',
        'A1_AppAC_Both': 'QoS+Align',
    }
    opt_df['strategy_label'] = opt_df['workload'].map(label_map).fillna(opt_df['workload'])
    label_order = [label_map[k] for k in order]
    
    # 1. C-state split
    pivot = opt_df.set_index('strategy_label')[[c for c in ['cstate_POLL_residency_pct', 'cstate_C6_residency_pct'] if c in opt_df.columns]].reindex(label_order)
    bottom = np.zeros(len(pivot))
    colors = ['#8c8c8c', '#4c72b0']
    for idx, col in enumerate(['cstate_POLL_residency_pct', 'cstate_C6_residency_pct']):
        if col not in pivot.columns:
            continue
        axes[0].bar(pivot.index, pivot[col].fillna(0), bottom=bottom, color=colors[idx], label=col.replace('cstate_', '').replace('_residency_pct', ''))
        bottom = bottom + pivot[col].fillna(0).to_numpy()
    axes[0].set_title('POLL vs C6 Residency [Concurrency = 8]')
    axes[0].set_ylabel('Share of cpuidle time (%)')
    axes[0].set_xlabel('Optimization Strategy')
    axes[0].set_ylim(0, 100)
    axes[0].tick_params(axis='x', rotation=25)
    axes[0].legend(loc='upper right')
    
    # 2. Total Power
    if 'total_power_W' in opt_df.columns:
        sns.barplot(data=opt_df, x='strategy_label', y='total_power_W', order=label_order, ax=axes[1], palette='plasma')
        axes[1].set_title('Average System Power (W) [Concurrency = 8]')
        axes[1].set_ylabel('Power (W)')
        axes[1].set_xlabel('Optimization Strategy')
        axes[1].tick_params(axis='x', rotation=25)
        
    # 3. Tool Duration (Latency)
    if 'tool_avg_duration_s' in opt_df.columns:
        sns.barplot(data=opt_df, x='strategy_label', y='tool_avg_duration_s', order=label_order, ax=axes[2], palette='magma')
        axes[2].set_title('Tool Execution Latency [Concurrency = 8]')
        axes[2].set_ylabel('Avg Tool Duration (s)')
        axes[2].set_xlabel('Optimization Strategy')
        axes[2].tick_params(axis='x', rotation=25)
        
    plt.tight_layout()
    plt.savefig(os.path.join(out_dir, 'engineering_optimizations.png'))
    plt.close()

def generate_markdown_report(df, out_dir):
    """Generate a markdown report with tables."""
    # Filter out both new batch runs and old legacy batch runs from standard summary
    std_df = df[~df['is_batch'] & ~df['is_legacy_batch']].groupby(['workload', 'cstate_config']).mean(numeric_only=True).round(2).reset_index()
    
    cols_to_show = [
        'workload', 'cstate_config', 'duration_s', 'cstate_C6_residency_pct', 
        'total_power_W', 'gpu_util_avg_pct', 'mem_used_peak_GB', 
        'llm_avg_duration_s', 'tool_avg_duration_s'
    ]
    
    # Keep only columns that exist
    cols_to_show = [c for c in cols_to_show if c in std_df.columns]
    
    table_md = std_df[cols_to_show].to_markdown(index=False)
    
    report = f"""# Agentic Workload Profiling Results

## Key Metrics Summary
{table_md}

## Visualizations Generated
- `cstate_residency.png`: C6 sleep states by workload
- `duration_and_energy.png`: Performance and Power overhead of C-states
- `latency_breakdown.png`: Bottleneck analysis (LLM vs Tools)
- `resource_utilization.png`: GPU and Memory usage patterns
- `scaling_experiments.png`: Throughput vs Latency under concurrency
- `concurrency_power_moat.png`: Power optimization and C-state alignment via concurrency
- `engineering_optimizations.png`: POLL vs C6 split, power, and tool latency for the four optimization strategies


"""
    with open(os.path.join(out_dir, 'results_report.md'), 'w') as f:
        f.write(report)

def main():
    parser = argparse.ArgumentParser(description="Plot metrics from agentic experiment summary table.")
    parser.add_argument('--input', type=str, default='results/summary_table.csv', help='Path to summary_table.csv')
    parser.add_argument('--output_dir', type=str, default='results/plots', help='Directory to save plots')
    args = parser.parse_args()
    
    if not os.path.exists(args.input):
        print(f"Error: Input file {args.input} not found.")
        return
        
    os.makedirs(args.output_dir, exist_ok=True)
    setup_plotting()
    
    df = pd.read_csv(args.input)
    # Filter out anomalous runs
    anomalous_runs = ['LangChain_QA_c6on_trial3', 'SWEAgent_Coding_c6off_trial1']
    df = df[~df['run_name'].isin(anomalous_runs)]
    df = calculate_derived_metrics(df)
    
    print("Generating C-State Residency plots...")
    plot_cstate_residency(df, args.output_dir)
    
    print("Generating Duration and Energy plots...")
    plot_duration_and_energy(df, args.output_dir)
    
    print("Generating Latency Breakdown plots...")
    plot_latency_breakdown(df, args.output_dir)
    
    print("Generating Resource Utilization plots...")
    plot_gpu_and_memory(df, args.output_dir)
    
    print("Generating Scaling Experiment plots...")
    plot_scaling_experiments(df, args.output_dir)
    
    print("Generating Concurrency Power plots...")
    plot_concurrency_power_moat(df, args.output_dir)
    
    print("Generating Engineering Optimizations plots...")
    plot_optimizations(df, args.output_dir)
    
    print("Generating Markdown Report...")
    generate_markdown_report(df, args.output_dir)
    
    print(f"Done! All plots and reports saved to: {args.output_dir}")

if __name__ == "__main__":
    main()
