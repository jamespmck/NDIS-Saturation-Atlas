# NDIS Atlas: mathematics and implementation

These definitions describe the active dashboard of recorded NDIS activity. It does not claim to visualise access or rights metrics or give a complete picture of workforce capability. Source periods are retained; missing and incompatible observations are withheld. Workforce indicators are a possible future extension described in `docs/workforce_metrics.md`.

## Measures and denominators

For area $a$, service $s$, quarter $t$, let $P$ denote source-specific funded plans/participants, $N_a$ fixed validated 2025 resident population, $F$ reported mean committed funding, $U$ reported utilisation (%), and $V$ source-specific active providers.

Funded plans per 1,000 residents, and providers per 1,000 plans or per 100 plans:

$$
D_{a,s,t}=1000\frac{P_{a,s,t}}{N_a},\qquad
R^{(1000)}_{a,s,t}=1000\frac{V_{a,s,t}}{P_{a,s,t}},\qquad
R^{(100)}_{a,s,t}=100\frac{V_{a,s,t}}{P_{a,s,t}}.
$$

Funding and utilisation retain the published statistics. Where matching source totals are published, their definitions are:

$$
F=\frac{\text{committed funding for the source cohort and period}}{\text{matching funded participants}},
\qquad U=100\frac{\text{payments in the source exposure}}{\text{matching committed funding}}.
$$

All-support funding is annualised. Support coordination funding and providers use six-month exposure, with a broader provider payment-management scope, for national and local extracts. These bases are not interchangeable. Provider density describes recorded presence, not available capacity.

Invalid population denominators make $D$ unavailable. Missing numerators and zero/missing denominators make ratios unavailable. Overlapping item-payment participant counts cannot substitute for $P$.

Code: `app/ndis_explorer.py:prepare_panel`; source statistics and service definitions: `src/build_support_panel.py`.

## Benchmarks

Write the positive, basis-compatible reference for measure $m$ as $B_{a,s,t}(m)$. For plan rates, mean funding and utilisation, National mean uses the explicit Australia observation:

$$
B^{\mathrm{national}}_{a,s,t}(m)=m_{\mathrm{Australia},s,t}.
$$

For LOCAL provider-density comparisons, National mean is the arithmetic mean of compatible service-area provider rates, including the selected area, with at least two areas:

$$
B^{\mathrm{national}}_{a,s,t}(R)=\frac{1}{|A_{s,t}|}\sum_{j\in A_{s,t}}R_{j,s,t}.
$$

The national unique-provider count and repeated local provider counts have different geographic aggregation. No provider counts are summed, and the national unique-provider ratio is not used as a local scarcity threshold. Australia's own provider statistic is retained separately; its national self-comparison equals zero. National actual values and quarter changes are shown alongside that structural zero. Australia's provider-density comparison with local remoteness or other-area peers is withheld for the same aggregation reason.

The other-area median excludes Australia and the selected area:

$$
B^{\mathrm{median}}_{a,s,t}(m)=
\operatorname{median}\{m_{j,s,t}:j\ne a,\ j\ne\mathrm{Australia}\}.
$$

The remoteness mean averages available observations for the same service, quarter and validated remoteness class, including the selected area and excluding Australia. If $G_{a,s,t,m}$ is that set:

$$
B^{\mathrm{remote}}_{a,s,t}(m)=
\frac{1}{|G_{a,s,t,m}|}\sum_{j\in G_{a,s,t,m}}m_{j,s,t}.
$$

The class is the largest share of published Census 2021 usual-resident counts, joined from mesh block to SA1 to ABS Remoteness Area, and from mesh block to LGA 2021 to the official NDIA service-district crosswalk. These are whole-LGA approximations of service areas. Every class share, unclassified share and dominant population share is retained. A tie, no positive population, or unclassified population capable of reversing the leader makes the classification unavailable. A plurality below 50% remains explicitly labelled as mixed. ACT is population-dominant Major Cities, derived by the same process as every other area.

At least two finite, compatible area values, including at least one area other than the selected area, are required. Peer counts accompany comparisons. The arithmetic benchmark is unweighted across areas; population weighting determines the class, not the peer mean. The 2021 composition does not replace the fixed 2025 ERP rate denominator. Published mesh-block counts are randomly adjusted for confidentiality and need not sum to the separately published national Census count.

Sources, hashes, row counts, coverage and join checks are retained in `data/audits/remoteness_population_validation_2021.json`. Code: `src/ndis_remoteness.py`. Full composition: `data/processed/service_area_remoteness_population_detail_2021.csv`.

Historical baseline uses each measure's first positive compatible observation for the selected area, excluding explicitly unverified inherited primitive sources. Such observations remain visible and labelled in history but cannot enter model fitting, forecast tails or historical-baseline references. Previous quarter requires the immediately preceding calendar quarter and does not bridge gaps:

$$
B^{\mathrm{previous}}_{a,s,t}(m)=m_{a,s,t-1}.
$$

Future country/peer benchmarks use projected values. Historical baselines remain observed. Annualised funding is not compared with six-month funding; incompatible observations are excluded.

Code: `app/ndis_explorer.py:_reference` and `validated_remoteness`.

## Trends and signed ranking

The intermediate index is:

$$
I_{a,s,t}(m)=100\frac{m_{a,s,t}}{B_{a,s,t}(m)}.
$$

Both the combined trend graph and ranking display the signed deviation from the benchmark, centred at zero:

$$
\Delta_{a,s,t}(m)=100\left(\frac{m_{a,s,t}}{B_{a,s,t}(m)}-1\right)=I_{a,s,t}(m)-100.
$$

Trends compare Q1 with the Q1 benchmark, Q2 with the Q2 benchmark, and so on. Their benchmark menu contains National mean, Remoteness mean and Other-area median only; fixed historical baselines and previous-quarter values are not trend references. Future area values are compared with projected benchmarks for that same future quarter. Observations are solid and projections dashed. Missing values, non-consecutive quarters and changes in basis break the line.

+20 means 20% above the reference; -20 means 20% below. These are relative percentage differences, including for utilisation, not percentage-point differences. The positive and negative segments are $\max(\Delta,0)$ and $\min(\Delta,0)$.

Areas run from the most positive $\Delta$ at the top to the most negative at the bottom. Ties share the minimum rank and display alphabetically. Missing comparisons have no rank and appear last. Floating-point differences within $10^{-10}$ of zero are treated as equality. Dots mark equality; grey crosses mark unavailable comparisons.

Code: `normalised_history`, `trend_chart`, `ranking_data` and `ranking_chart` in `app/ndis_explorer.py`.

## Saturation indicators

Committed funding per 1,000 residents combines plan coverage and mean funding:

$$
C_{a,s,t}=D_{a,s,t}F_{a,s,t}.
$$

This retains the source funding period. It is not provider revenue, measured demand or unmet need. The chart uses:

$$
X=100\frac{C}{B(C)},\qquad Y=100\frac{U}{B(U)},\qquad
\text{bubble size}=R^{(100)}.
$$

The reference $B(C)$ is calculated for the combined density itself. A mean of area funding densities is not replaced by the product of separate average plan rates and average funding.

Only same-quarter spatial references are offered in Saturation. With an explicit relative comparison margin $d$ percent, the descriptive combined metric pattern requires:

$$
\mathbb{1}\left[X>100+d\ \land\ Y<100-d\
\land\ R^{(100)}<B\left(R^{(100)}\right)(1-d/100)\right].
$$

Every required value and reference must be available and comparable; otherwise the area is unclassified. The pattern describes recorded funding, utilisation and paid-provider presence. It is not an access, rights or workforce-capability metric. Funding density and provider density share the same plan count, so the conditions are not independent evidence. Benchmark sensitivity and each component's relative margin remain inspectable.

Code: `saturation_data` and `saturation_chart` in `app/ndis_explorer.py`.

## Machine-learned projections

Each primitive (plan count, mean funding, utilisation, provider count) selects a pooled Ridge model or carry-forward for the selected service. Training uses local areas. Australia is excluded as a duplicated training geography and receives predictions from its explicit observed history.

For target quarter $t$, four consecutive preceding values are required. The four predictors and target must share the same non-empty measurement basis. A change or missing basis breaks the training window; a forecast tail cannot cross that break. Shorter compatible histories use an explicitly labelled persistence fallback. Define:

$$
q_t=\max\left(1,\frac14\sum_{j=1}^{4}|y_{t-j}|\right),\qquad
\mathbf{x}_t=\frac1{q_t}
\begin{bmatrix}y_{t-1}-y_{t-2}\\y_{t-2}-y_{t-3}\\y_{t-3}-y_{t-4}\end{bmatrix},
\qquad z_t=\frac{y_t-y_{t-1}}{q_t}.
$$

Feature means and standard deviations are fitted on each training fold only. With standardised features $\widetilde{\mathbf{x}}$, Ridge minimises:

$$
\sum_{i\in\mathrm{training}}
\left(z_i-\beta_0-\widetilde{\mathbf{x}}_i^\top\boldsymbol{\beta}\right)^2
+\alpha\sum_{j=1}^{3}\beta_j^2.
$$

The intercept is unpenalised. Candidate penalties are $\{0.1,1,10,100\}$. At least eight training rows and an eligible chronological fold are required. Each fold trains strictly before its validation quarter.

## Projection selection, evaluation and bounds

Penalty selection minimises mean chronological-fold normalised MAE; exact ties favour the larger penalty:

$$
\mathrm{MAE}_v=\frac1{n_v}\sum_{i\in v}|\widehat z_i-z_i|,
\qquad \alpha^*=\arg\min_\alpha\frac1K\sum_{v=1}^{K}\mathrm{MAE}_v.
$$

Persistence predicts $z=0$, so its fold error is the mean of $|z|$. Compare its development-fold score with the best Ridge score before touching the latest quarter; ties favour carry-forward. The latest actual quarter evaluates this selected policy independently. Production Ridge models are refitted only when selected, using eligible verified-source observations including the latest quarter. Explicitly unverified inherited seed observations cannot enter samples or forecast tails.

Future primitive values are reconstructed recursively:

$$
\widehat y_{t+h}=\widehat y_{t+h-1}+q_{t+h}\widehat z_{t+h}.
$$

Each step recomputes scale and features from the latest four observed/projected values. Counts are bounded below by zero and utilisation to [0,100]; negative funding predictions are withheld. Missing latest observations stay unavailable. Sparse or non-consecutive history, or insufficient pooled evidence, uses a labelled persistence fallback, locked for the selected horizon. A historical cutoff removes later observations before learning.

Rates use selected-policy primitive counts and valid fixed population. Horizons are 1-8 quarters. Rolling-origin checks report primitive levels and derived rates only where eligible observed targets and earlier policy-selection evidence exist. Empty horizons explicitly lack eligible evidence. These checks do not validate future benchmark gaps or provide calibrated intervals. A selected model may lose the untouched holdout after winning development folds; that outcome remains disclosed rather than being used to reselect it.

Code: `app/ndis_projection.py`. Selected penalties, coefficients, training dates and errors are inspectable in the model diagnostics below.

## Atlas and payment evidence

Atlas colours use differences in the metric's original units:

$$
\text{map score}=m_{a,t}-B_{a,t}(m).
$$

The competition metric retains the source top-ten provider payment share:

$$
H_{10}=100\frac{\text{payments to the top ten providers}}{\text{all covered payments}}.
$$

Its exposure period is labelled separately from the snapshot date. Provider change uses the previous observed area snapshot:

$$
g_{a,t}=100\left(\frac{V_{a,t}}{V_{a,\mathrm{previous\ observed}}}-1\right).
$$

Fine-service payment evidence sums reported payments for reviewed explicit item codes. Suppressed amounts are omitted, so totals can be lower bounds. The preceding-12-month windows overlap; they are not independent quarterly spending. Item participant counts are not unique across items.

Code: `app/ndis_atlas_app.py`, `app/gm_map.py` and `src/build_support_panel.py`.

## National reconciliation

For measures with an explicit national total:

$$
A_t=100\frac{\sum_{a\ne\mathrm{Australia}}m_{a,t}}{m_{\mathrm{Australia},t}},
\qquad E_t=m_{\mathrm{Australia},t}-\sum_{a\ne\mathrm{Australia}}m_{a,t}.
$$

The three measures are funded plans, fixed population and reported payments. Providers are not summed because they can operate in multiple areas. Residuals are disclosed, not silently allocated. Missing/zero national denominators are withheld.

Code: `app/ndis_atlas_app.py:_reconciliation` and `_data_method`.

## Re-running and auditing

```powershell
python -m pip install -r requirements.txt
python -m src.update_ndis_master --no-download
python -m src.build_support_panel
python -m streamlit run app/ndis_service_area_dashboard.py
```

The source bundle includes working code, tests, notebooks, documentation, dependency declarations and SHA-256 hashes. It reflects local edits and needs no commit. Published datasets are downloaded separately from Data; source receipts identify retained raw inputs and checksums.

The implementation map above identifies the active modules. Earlier scripts and experiments remain available for inspection and do not override the active methods.

## Analytical findings beneath the Atlas

Findings are recalculated for the selected measure, snapshot and benchmark. The candidate rules are evaluated in this order, with up to three supported findings shown:

1. **Widening benchmark gap.** Compare each area's signed gap with the immediately preceding calendar quarter. Require the gap to retain its sign and its absolute magnitude to increase by at least `max(0.01, 0.01 * median(abs(observed level)))` in that measure's native units. This screens out rounding noise; it is not a significance test. Report the largest eligible widening. A same-side streak requires uninterrupted, verified observations in each of up to four recent quarters. Missing and explicitly unverified observations break the streak.
2. **Related measures.** For concentration, identify above-reference concentration together with below-reference utilisation. For funding or utilisation, identify above-reference mean budgets together with below-reference utilisation. For plan density, identify above-reference plans per resident together with below-reference providers per plan. Each component uses the selected benchmark. These combinations are exploratory associations and do not establish causes or service adequacy.
3. **Provider growth relative to plan growth.** For provider measures, compare verified observations in consecutive quarters. Report cases where plans grow and provider density falls by more than 1%. Provider-density change is `100 * ((V_now / P_now) / (V_previous / P_previous) - 1)`. Zero or unavailable denominators are excluded. Providers are never summed across districts.
4. **Geographic scale.** Compare the proportion of comparable areas on each side of the selected benchmark with those areas' share of reported funded plans. Report the side with the largest difference only when the two shares differ by at least 10 percentage points and at least five areas have positive, reported plan counts. These are funded-plan shares, not population shares, access rates or provider capacity.

The Atlas does not fill an insight slot with a highest/lowest listing merely to reach three findings. Unsupported patterns and missing evidence remain explicit. The working rules are in `app/ndis_findings.py`; context and same-quarter references are assembled in `app/ndis_atlas_app.py`.
