# Four-season model evaluation · public execution log

English · [한국어](execution-plan.ko.md)

<a name="54-최종-평가-실행"></a>

## 5.4 Final evaluation procedure

The frozen PostgreSQL training and evaluation sample was exported read-only. Windows Python compared the official forecast and the correction candidates on the same hours and actuals.

<a name="54-실제-실행-결과"></a>

## 5.4 Final evaluation results

Final training covered 8,675 hours and the final test covered 8,735. The official forecast MAE was 309.35 MW, and weather Ridge reached 323.42 MW. The paired 95% interval from seven-day block resampling was +5.98 to +20.41 MW. The official forecast was retained. [Phase 5 report](phase-5-report.md)

<a name="phase-5-후속-탐색"></a>

## Phase 5 follow-up exploration

After the final evaluation, a tree-boosting correction with forecast temperature was tested over the same period. Its MAE was 312.46 MW. [Follow-up experiment](phase-5-report.md#exploratory-tree-boosting)
