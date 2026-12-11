"""Standalone 180-dpi evidence figures, with source units and synthetic labels."""
import json
from pathlib import Path

BLUE, GOLD, CHARCOAL, GRID = '#386cb0', '#c6922c', '#30343b', '#dddddd'


def render_figures(raw, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'axes.spines.top': False,
                         'axes.spines.right': False, 'axes.labelcolor': CHARCOAL, 'text.color': CHARCOAL})
    folder = Path(output) / 'figures'
    folder.mkdir()
    source = raw['faults']
    start, end = source['metadata']['play_start'], source['metadata']['play_end']
    faults = source['ground_truth']['faults'] + source['ground_truth'].get('injections', [])
    for key, point in source['points'].items():
        runs = [row for row in point['runs'] if start <= row['sample_index'] < end and row['status'] in ('normal', 'anomaly')]
        observations = point['observations']
        actual = {row['sample_index']: row['value'] for row in observations if row['quality'] == 'good'}
        scored = {row['sample_index']: row for row in runs}
        indices = list(range(start, end))
        for mode in ('prediction', 'residual'):
            fig, ax = plt.subplots(figsize=(12, 4.2))
            if mode == 'prediction':
                x = [row['sample_index'] for row in observations]
                ax.plot(x, [actual.get(i, float('nan')) for i in x], color=CHARCOAL, lw=1, label='Observed')
                ax.plot(indices, [scored[i]['predicted'] if i in scored else float('nan') for i in indices],
                        color=BLUE, lw=1, ls='--', label='One-step prediction')
                events = [row for row in source['events'] if row['point_key'] == key and start <= row['sample_index'] < end]
                ax.scatter([row['sample_index'] for row in events], [actual.get(row['sample_index'], float('nan')) for row in events],
                           color=GOLD, marker='x', s=35, linewidths=1.5, label='Episode trigger', zorder=4)
                missing_events = [row for row in events if row['sample_index'] not in actual]
                for index, event in enumerate(missing_events):
                    ax.axvline(event['sample_index'], color=GOLD, ls=':', lw=1.2,
                               label='Trigger at missing value' if index == 0 else None)
            else:
                ax.plot(indices, [scored[i]['residual'] if i in scored else float('nan') for i in indices], color=BLUE, lw=1, label='Absolute residual')
                ax.plot(indices, [scored[i]['threshold'] if i in scored else float('nan') for i in indices], color=CHARCOAL, ls='--', lw=1, label='Threshold')
            first = True
            for fault in faults:
                if fault['point_key'] == key:
                    ax.axvspan(fault['start_index'], fault['end_index'] + 1, facecolor=GOLD, alpha=.16,
                               hatch='//', edgecolor=GOLD, label='Synthetic injection' if first else None)
                    first = False
            unit = '°C' if point['unit'] == 'degC' else 'source unit unspecified' if point['unit'] == 'unknown' else point['unit']
            ax.set(xlim=(start, end), xlabel='Original sample index (5 seconds per sample)', ylabel=unit)
            ax.ticklabel_format(axis='x', style='plain', useOffset=False)
            ax.grid(axis='y', color=GRID, lw=.6)
            ax.set_title(f'Historical replay · {key} · {mode}', loc='left', fontweight='bold', pad=34)
            fig.text(.09, .86, 'Injected faults are synthetic; events are numerical warnings, not confirmed equipment faults.', fontsize=9)
            ax.legend(loc='upper left', ncols=3, frameon=False, fontsize=8)
            fig.subplots_adjust(left=.09, right=.98, top=.79, bottom=.16)
            fig.savefig(folder / f'{key}-{mode}.png', dpi=180, facecolor='white')
            plt.close(fig)
    rows = raw['summary']['detection']['by_type']
    fig, ax = plt.subplots(figsize=(10, 4.4))
    values = [(row['detection_rate'] or 0) * 100 for row in rows]
    ax.barh([row['type'] for row in rows], values, color=BLUE, height=.65)
    for index, row in enumerate(rows):
        ax.text(values[index] + 1, index, f"{row['detected']}/{row['count']}", va='center', fontsize=10)
    ax.set(xlim=(0, 112), xlabel='Detected synthetic faults (%)', xticks=(0, 25, 50, 75, 100))
    ax.invert_yaxis();ax.grid(axis='x', color=GRID, lw=.6);ax.set_axisbelow(True)
    fig.suptitle('Historical replay · detection by injected type', x=.19, ha='left', fontsize=12, fontweight='bold')
    fig.text(.19, .89, 'Synthetic injections · labels: detected / injected count · same-point trigger in [start, end + 12].', fontsize=9)
    fig.subplots_adjust(left=.19, right=.95, top=.81, bottom=.15)
    fig.savefig(folder / 'detection-by-type.png', dpi=180, facecolor='white');plt.close(fig)
    accuracy = raw['summary']['forecast_accuracy']
    fig, axes = plt.subplots(1, len(accuracy), figsize=(12, 4.4), squeeze=False)
    for ax, (key, row) in zip(axes[0], accuracy.items()):
        values = [row['one_step']['mae'], row['one_step']['persistence_mae'], row['multistep']['mae'], row['multistep']['persistence_mae']]
        labels = ['Model\n1 step', 'Persistence\n1 step', 'Model\n1–12 steps', 'Persistence\n1–12 steps']
        ax.bar(range(4), values, color=[BLUE, 'white', BLUE, 'white'], edgecolor=[BLUE, CHARCOAL, BLUE, CHARCOAL], linewidth=1)
        ax.set_xticks(range(4), labels, fontsize=8);ax.set_ylim(bottom=0)
        ax.set_title(key, loc='left', fontsize=10);ax.set_ylabel('MAE · ' + ('°C' if row['unit'] == 'degC' else 'source unit unspecified'))
        ax.grid(axis='y', color=GRID, lw=.6);ax.set_axisbelow(True)
        for index, value in enumerate(values):ax.annotate(f'{value:.4g}', (index, value), xytext=(0, 4), textcoords='offset points', ha='center', fontsize=8)
        ax.margins(y=.16)
    fig.suptitle('Historical replay · prediction error and persistence', x=.07, ha='left', fontsize=12, fontweight='bold')
    fig.text(.07, .89, 'Clean session only; paired valid samples · synthetic injections are evaluated in the separate faults session.', fontsize=9)
    fig.subplots_adjust(left=.07, right=.98, top=.78, bottom=.19, wspace=.45)
    fig.savefig(folder / 'mae-comparison.png', dpi=180, facecolor='white');plt.close(fig)


def write_report(raw, output):
    result = raw['summary']
    fmt = lambda value: '—' if value is None else f'{value:.6g}'
    lines = ['# 历史回放与合成故障检测评估', '',
        '**本报告只评价公开历史数据回放和人为合成故障，不是现场工业故障诊断或工厂验收。**', '',
        f"clean：`{raw['clean']['session']}`；faults：`{raw['faults']['session']}`。",
        '两个会话的模型参数、配置、阈值与区间宽度逐项相同；回放中模型不重训。所有数字及有界原始计算记录在metrics.json，重新调用recompute即可重算。', '',
        '## 指标定义', '',
        '- 检出：同测点的规则/预测事件触发索引在故障[start, end+12]内；end为含末端索引。延迟为触发索引−start，乘5得到数据秒，不能称墙钟报警延迟。',
        '- 误报按事件段计数，排除同测点真实缺失窗口及12步容差。综合分母为10个有缺失规则的测点×播放数据小时；其中3点另有预测检测。',
        '- 一步和1–12步MAE仅取clean播放段有效、连续且状态normal/anomaly的记录，并与相同有效样本的持续值配对。覆盖率是经验残差区间的实测比例，没有0.99保证。',
        '- min_consecutive只离线重组已存标记，服务器配置不变；缺失规则事件保持原样。', '',
        '## 检出、漏检与延迟', '', '| 类型 | 数量 | 检出 | 检出率 | 延迟中位数/最大（样本） | 延迟中位数/最大（数据秒） | 预测残差 / 缺失规则 |', '| --- | --- | --- | --- | --- | --- | --- |']
    for row in result['detection']['by_type']:
        lines.append(f"| {row['type']} | {row['count']} | {row['detected']} | {fmt(row['detection_rate'])} | {fmt(row['median_delay_samples'])} / {fmt(row['max_delay_samples'])} | {fmt(row['median_delay_data_seconds'])} / {fmt(row['max_delay_data_seconds'])} | {row['detected_by_forecast']} / {row['detected_by_rule']} |")
    lines.extend(['', '## 误报', '', '| 会话 | 误报段数 | 数据小时 | 测点小时 | 次/测点/小时 |', '| --- | --- | --- | --- | --- |'])
    for name, row in [('clean', result['clean_false_alarms']), ('faults窗口外', result['faults_outside_window'])]:
        lines.append(f"| {name} | {row['false_count']} | {fmt(row['data_hours'])} | {fmt(row['point_hours'])} | {fmt(row['false_per_point_hour'])} |")
    lines.extend(['', '## 预测精度与覆盖率', '', '| 测点 / 算法 | 一步MAE / 持续值 | 1–12步MAE / 持续值 | 覆盖率 / 名义 |', '| --- | --- | --- | --- |'])
    for key, row in result['forecast_accuracy'].items():
        lines.append(f"| {key} / {row['algorithm']} | {fmt(row['one_step']['mae'])} / {fmt(row['one_step']['persistence_mae'])} | {fmt(row['multistep']['mae'])} / {fmt(row['multistep']['persistence_mae'])} | {fmt(row['interval_coverage']['empirical'])} / 0.99 |")
    lines.extend(['', '温度为°C，压力和流量单位仍未注明；不同测点MAE不能共用数值尺度比较。各步样本数、覆盖率和误差见JSON。', '',
        '## 离线连续次数敏感性', '', '| 连续次数 | 检出 / 总数 | clean误报次/测点/小时 |', '| --- | --- | --- |'])
    for row in result['sensitivity']:
        lines.append(f"| {row['min_consecutive']} | {row['detection']['detected']} / {row['detection']['count']} | {fmt(row['clean_false_alarms']['false_per_point_hour'])} |")
    expectations = {'dropout': '缺失规则应检出', 'noise': '预期较易检出', 'oscillation': '预期较易检出', 'spike_train': '预期较易检出',
                    'step': '可能漏检：持续超限次数不足', 'drift': '预计漏检：单步变化较小', 'freeze': '预计漏检或较高延迟'}
    lines.extend(['', '## 预期与实际', '', '| 类型 | 事前预期 | 实际检出 |', '| --- | --- | --- |'])
    for row in result['detection']['by_type']:
        lines.append(f"| {row['type']} | {expectations[row['type']]} | {row['detected']}/{row['count']} |")
    missed = [row['id'] for row in result['detection']['faults'] if not row['detected']]
    lines.extend(['', '未检出的注入：' + ('、'.join(missed) if missed else '本固定计划中无漏检') + '。', '',
        '数值检出不能确诊设备原因。故障类型、幅度和阈值未在查看结果后调整；实际每类数量见表，样本较少，不能外推现场检出率。注入不覆盖未采集的物理机理；无现场标签；短时加速回放不代表24小时稳定或工业验证。', '',
        '## 图', ''])
    for path in sorted((Path(output) / 'figures').glob('*.png')):
        lines.extend([f'![{path.stem}](figures/{path.name})', ''])
    (Path(output) / '评估结果.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
