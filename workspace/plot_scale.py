"""Standalone publication-friendly figures from measured JSON (no projections)."""
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(__file__).parent;out=root/'evidence/charts';out.mkdir(exist_ok=True)
fig,axes=plt.subplots(1,2,figsize=(11,4.5),layout='constrained')
for port,name,color in ((8001,'MedSync','#246b98'),(8002,'SlideFlow','#148575')):
    data=json.loads((root/f'evidence/artifacts-{port}/benchmark-results.json').read_text())['sizes']
    sizes=[int(k) for k in data]
    axes[0].plot(sizes,[data[str(k)]['median_mb_per_second'] for k in sizes],marker='o',label=name,color=color)
    axes[1].plot(sizes,[data[str(k)]['median_ready_seconds'] for k in sizes],marker='o',label=name,color=color)
for ax in axes:
    ax.set_xlabel('Source image size (MB, decimal)');ax.grid(alpha=.2);ax.legend();ax.set_ylim(bottom=0)
axes[0].set_ylabel('Median verified transfer throughput (MB/s)')
axes[1].set_ylabel('Median enqueue-to-ready time (seconds)')
fig.suptitle('Local image pipeline • five repeats per size • shared i5 laptop')
fig.savefig(out/'artifact-performance.png',dpi=180);fig.savefig(out/'artifact-performance.svg');plt.close(fig)
recovery=json.loads((root/'evidence/recovery-campaign/trials.json').read_text())
fig,ax=plt.subplots(figsize=(8,4),layout='constrained')
ax.plot([r['trial'] for r in recovery],[r['recovery_seconds'] for r in recovery],marker='o',color='#148575')
ax.axhline(30,linestyle='--',color='#b44b42',label='30-second target');ax.set_ylim(0,35)
ax.set(xlabel='Forced worker-kill trial',ylabel='Time to published result (seconds)',title='30 repeated recovery trials • one publication per run')
ax.grid(alpha=.2);ax.legend();fig.savefig(out/'recovery.png',dpi=180);plt.close(fig)
summary=root/'evidence/scale-summary.json'
if summary.exists():
    rows=json.loads(summary.read_text())
    if rows:
        fig,axes=plt.subplots(2,1,figsize=(11,7),layout='constrained')
        labels=[r['scenario'] for r in rows]
        axes[0].bar(labels,[r['median_p95_ms'] for r in rows],color='#246b98')
        axes[0].set_ylabel('Median per-repeat p95 (ms)')
        axes[1].bar(labels,[r['median_success_rps'] for r in rows],color='#148575')
        axes[1].set_ylabel('Median successful requests/second')
        for ax in axes:ax.tick_params(axis='x',rotation=30);ax.grid(axis='y',alpha=.2)
        fig.suptitle('Measured mixed HTTP workloads • independent apps sharing one laptop')
        fig.savefig(out/'workload-performance.png',dpi=180);fig.savefig(out/'workload-performance.svg')
        plt.close(fig)
print('Measured-data charts saved.')
