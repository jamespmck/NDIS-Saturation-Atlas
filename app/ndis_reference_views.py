"""Task-focused documentation and inspectable, scoped data exports."""
from __future__ import annotations

import math
import re
from collections import Counter
import pandas as pd
import streamlit as st
from ndis_supply import competition_evidence
from ndis_palette import info

# The project also permits earlier Streamlit versions without deferred files.
_MODERN_TABLES = tuple(int(part) for part in st.__version__.split('.')[:2]) >= (1, 58)


def documentation(view_url=None):
    url=view_url or (lambda view:'?view='+view.replace(' ','+'))
    with st.container(key='reading_content'):
        st.subheader('Documentation')
        st.markdown('### Choose a question')
        st.markdown(
            f'- [Where do recorded measures differ?]({url("Atlas")}) — compare service areas on the map.\n'
            f'- [What has changed in an area?]({url("Service Area Trends")}) — inspect history and its benchmark.\n'
            f'- [How do areas compare?]({url("Service Area Ranking")}) — order a selected measure and pin an area.\n'
            f'- [Which measures occur together?]({url("Saturation")}) — explore recorded market patterns.\n'
            f'- [What are the underlying values?]({url("Data")}) — inspect source periods and download records.'
        )
        st.markdown('### Read a comparison')
        st.write('Choose a service, area and snapshot, then check the benchmark. For example, '
                 'a +20% difference means the recorded value is 1.2 times its reference. '
                 'For utilisation, 60% compared with 50% is +20% relative difference '
                 'and +10 percentage points. These are different quantities.')
        st.write('The Atlas map and table show differences in the original units. In the example '
                 'above they show +10 percentage points. The Trends comparison and Ranking show '
                 'the relative difference of +20%.')
        st.markdown(
            '- **Atlas and Ranking** use plum for values below the reference and blue for values above it. '
            'Diagonal stripes on the map indicate missing values or comparisons. Horizontal stripes mark excluded areas.\n'
            '- **Trends** uses colours and symbols to identify measures. Dashed lines show exploratory estimates.\n'
            '- **Market patterns** uses plum diamonds for the combined pattern and blue circles for other complete records. '
            'Neither category indicates whether people can get the support they need.'
        )
        st.markdown('### Terms used in the atlas')
        st.markdown(
            '- **Snapshot:** the quarter to which the record refers; individual measures can cover different periods.\n'
            '- **Funded plans:** recorded plans or participants within the selected source scope.\n'
            '- **Provider presence:** recorded paid-provider activity, rather than spare capacity or workforce capability.\n'
            '- **Provider concentration:** the share of direct-to-provider payments received by the ten largest providers. '
            'In Data, choose All supports to see the share and its six-month support period, which ends three months before the snapshot.\n'
            '- **Utilisation:** recorded payments as a proportion of the relevant funding amount.\n'
            '- **Benchmark:** the selected comparison value; the graph or table identifies its basis.\n'
            '- **Unavailable:** a missing, suppressed or incompatible observation; it is never treated as zero.\n'
            '- **Exploratory estimate:** a modelled future value, distinguishable from observed history.'
        )
        st.markdown('### Plan a local discussion or advocacy submission')
        st.markdown(
            f'Choose a local area in [Service Area Trends]({url("Service Area Trends")}) or pin an area '
            f'visible in [Service Area Ranking]({url("Service Area Ranking")}). Select the service and '
            'snapshot, then open **Community and advocacy brief** below the chart.'
        )
        st.markdown(
            '1. **Discuss access.** Invite participants, advocates and providers to share what happens '
            'after a referral. Offer accessible ways to contribute. Get consent before sharing accounts '
            'and remove identifying details.\n'
            f'2. **Cite the evidence.** Name the comparison and check the value, period and coverage in [Data]({url("Data")}). '
            'Explain what local accounts add. For example, recorded psychology payments cannot establish '
            'waiting times, quality or unmet need.\n'
            '3. **Request a specific action.** For example, ask the local provider network to track new '
            'referrals for 12 weeks. After a further 30 days, report the share offered an appointment within 30 days of referral. '
            'Agree who will review the results with participants and set a date.'
        )
        st.markdown('### Check a finding')
        st.write('Key findings are recalculated for the selected measure, quarter and benchmark. '
                 'They examine consecutive changes, related measures and area or funded-plan shares. '
                 'Fewer findings appear when the evidence is limited.')
        st.markdown(f'[Inspect calculations, findings rules and sources]({url("Reproducibility")})')


def _slug(value):
    return re.sub(r'[^a-z0-9]+', '-', str(value).lower()).strip('-') or 'selection'


def _friendly(field, metrics):
    labels = {**metrics, 'quarter': 'Quarter', 'quarter_end_date': 'Snapshot date',
              'ndis_service_area': 'Service area', 'support_type': 'Service type',
              'funded_plans_count': 'Funded plans',
              'active_provider_count_quarter': 'Active providers (source scope)',
              'reported_item_payments': 'Reported 12-month item payments (AUD)',
              'top10_payment_share_pct': 'Top-ten provider payment share (%)',
              'concentration_support_period_start': 'Concentration period start',
              'concentration_support_period_end': 'Concentration period end',
              'concentration_source_url': 'Concentration source',
              'concentration_scope': 'Concentration coverage',
              'payment_status': 'Payment coverage', 'funding_unit': 'Funding unit'}
    if field in labels:
        return labels[field]
    for suffix, label in [('_availability', 'availability'), ('_source', 'source'),
                          ('_basis', 'measurement basis')]:
        if field.endswith(suffix):
            base = field[:-len(suffix)]
            return f'{labels.get(base, base.replace("_", " ").capitalize())} — {label}'
    return field.replace('_', ' ').capitalize()


def _display(frame):
    """Format the accessible HTML table, including explicit missing values."""
    shown = frame.copy()
    for column in shown:
        if pd.api.types.is_datetime64_any_dtype(shown[column]):
            shown[column] = shown[column].dt.strftime('%Y-%m-%d').fillna('Unavailable')
        elif pd.api.types.is_numeric_dtype(shown[column]):
            shown[column] = shown[column].map(lambda value: 'Unavailable' if pd.isna(value) else f'{value:,.2f}')
        else:
            shown[column] = shown[column].fillna('Unavailable').astype(str).replace('', 'Unavailable')
    return shown


def _grid(frame):
    """Keep numeric values sortable in the interactive grid."""
    options = {'placeholder': 'Unavailable'} if _MODERN_TABLES else {}
    st.dataframe(frame, hide_index=True, width='stretch', height=450, **options)


def _with_concentration(selected):
    """Attach only exact all-support matches from the same source as the map."""
    if selected.empty or not selected.support_type.eq('All supports').all():
        return selected
    keys = ['quarter_end_date', 'ndis_service_area']
    fields = ['top10_payment_share_pct', 'support_period_start', 'support_period_end', 'scope', 'source_url']
    evidence = pd.concat([competition_evidence(end) for end in selected.quarter_end_date.unique()],
                         ignore_index=True).reindex(columns=keys + fields)
    evidence['quarter_end_date'] = pd.to_datetime(evidence.quarter_end_date)
    evidence = evidence.rename(columns={name: 'concentration_' + name for name in fields[1:]})
    return selected.merge(evidence, how='left', on=keys, validate='one_to_one')


def _preview(selected, metrics):
    payments = ['reported_item_payments', 'payment_status']
    measures = ['top10_payment_share_pct', *metrics, 'funding_unit', 'funded_plans_count',
                'active_provider_count_quarter']
    # Many service types have payment records but no comparable plan measures.
    values = measures + payments if selected[list(metrics)].notna().any().any() else payments + measures
    fields = ['quarter', 'ndis_service_area', 'support_type', *values,
              'concentration_support_period_start', 'concentration_support_period_end',
              'source_period_end_date', 'source_release_date', 'funding_reference_months',
              'provider_reference_months']
    preview = selected[[field for field in fields if field in selected]].copy()
    if 'payment_status' in preview:
        preview['payment_status'] = preview.payment_status.replace({
            'reported_items_partial_suppression': 'Lower bound (some items suppressed)',
            'reported_items': 'Reported items',
            'unavailable_no_matching_source_items': 'Unavailable (no matching items)',
        })
    return preview


def _friendly_frame(frame,metrics):
    labels=[_friendly(field,metrics) for field in frame]
    counts=Counter(labels)
    result=frame.copy()
    result.columns=[label if counts[label]==1 else f'{label} ({field})' for field,label in zip(frame.columns,labels)]
    return result


def data_view(panel, frame, *, choice, types, service_label, sync, metrics, panel_path):
    view = 'Data'
    st.subheader(view)
    controls = st.columns([1.4, 1.4, 1])
    with controls[0]:
        support = choice('Service type', types(panel), 'data_support', 'support_type', view,
                         'All supports', lambda name: service_label(panel, name))
    with controls[1]:
        area = choice('Service area', ['All areas', *sorted(panel.ndis_service_area.unique())],
                      'data_area', 'service_area', view, 'All areas')
    quarters = (panel.loc[panel.support_type.eq(support)].sort_values('quarter_end_date', ascending=False)
                .quarter.drop_duplicates().tolist())
    with controls[2]:
        quarter = choice('Snapshot', ['All snapshots', *quarters], 'data_quarter', 'quarter',
                         view, quarters[0] if quarters else 'All snapshots')
    sync(view)
    selected = panel.loc[panel.support_type.eq(support)].copy()
    if area != 'All areas':
        selected = selected.loc[selected.ndis_service_area.eq(area)]
    history = selected.sort_values(['quarter_end_date', 'ndis_service_area'], ascending=[False, True])
    selected = history
    if quarter != 'All snapshots':
        selected = selected.loc[selected.quarter.eq(quarter)]
    record_label = 'record' if len(selected) == 1 else 'records'
    st.caption(f'{len(selected):,} {record_label} · {support} · {area} · {quarter}. Unavailable values remain distinct from zero.')
    if selected.empty:
        available = history.quarter.drop_duplicates().tolist()
        guidance = ('Available snapshots for this area include ' + ', '.join(available[:3]) + '.'
                    if available else 'Try another service type or service area.')
        info(f'No matching records. {guidance}')
    else:
        if area == 'All areas' and selected.ndis_service_area.eq('Australia').any():
            st.caption('All areas includes the Australia row. Exclude it when adding service-area totals.')
        if not selected[list(metrics)].notna().any().any():
            recorded = history.loc[history[list(metrics)].notna().any(axis=1), 'quarter']
            latest = f' Most recent snapshot with comparison measures for this selection is {recorded.iloc[0]}.' if len(recorded) else ''
            st.caption('No plan, funding, utilisation or provider measures are available for this selection.' + latest)
        if selected.payment_status.eq('reported_items_partial_suppression').any():
            st.caption('Some payment totals are lower bounds because suppressed items are excluded.')
        _selected_records(_with_concentration(selected), support, area, quarter, metrics)
    _full_datasets(panel, frame, panel_path, metrics)


def _selected_records(selected, support, area, quarter, metrics):
    primary = _preview(selected, metrics)
    preview = _friendly_frame(primary, metrics)
    _grid(preview)
    with st.expander('Accessible values — every matching record'):
        pages = max(1, math.ceil(len(preview) / 100))
        selection_key = _slug(f'{support}-{area}-{quarter}')
        page = int(st.number_input('Page of values (100 records per page)', min_value=1,
                                   max_value=pages, value=1, step=1, key=f'data_values_page_{selection_key}'))
        start = (page - 1) * 100
        st.caption(f'Page {page} of {pages} · records {start + 1 if len(preview) else 0}–{min(start + 100, len(preview))} of {len(preview):,}')
        st.table(_display(preview.iloc[start:start + 100]).reset_index(drop=True))
    with st.expander('Source periods, availability and provenance'):
        fields = [field for field in selected if
                  any(part in field for part in ['source', 'basis', 'availability', 'period', 'status',
                                                 'exposure', 'reference_months', 'concentration_scope'])]
        st.write('Each measure retains its source and measurement basis. Six-month exposure '
                 'statistics, annualised funding and rolling payments describe different periods.')
        _grid(_friendly_frame(selected[['quarter', 'ndis_service_area', *fields]], metrics))
    with st.expander('All fields, including remoteness composition'):
        _grid(_friendly_frame(selected,metrics))
    st.markdown('#### Download this selection')
    export = selected.copy()
    export['export_selected_benchmark'] = str(st.query_params.get('benchmark', 'Not selected'))
    export['export_note'] = 'Source observations only. Exclude Australia when adding service-area totals. Benchmark differences are shown on the relevant chart or map table.'
    stem = _slug(f'ndis-{support}-{area}-{quarter}')
    record_label = 'record' if len(export) == 1 else 'records'
    st.download_button(f'Download {len(export):,} selected {record_label} (CSV)', export.to_csv(index=False).encode(),
                       file_name=f'{stem}.csv', mime='text/csv', on_click='ignore')
    st.caption('The CSV retains every original field, including source identifiers, availability, '
               'measurement bases, funding units and available period fields. Blank CSV cells represent unavailable values.')


def _full_csv(data):
    """Build the complete CSV only on request where supported by Streamlit."""
    def generate():
        return data.to_csv(index=False).encode()
    return generate if _MODERN_TABLES else generate()


def _full_datasets(panel, frame, panel_path, metrics):
    with st.expander('Full datasets'):
        st.download_button(f'Download full service-type panel ({len(panel):,} records)',
                           _full_csv(panel), file_name=panel_path.name,
                           mime='text/csv', on_click='ignore')
        st.download_button(f'Download all-support canonical data ({len(frame):,} records)',
                           _full_csv(frame), file_name='master_ndis_service_area_quarter.csv',
                           mime='text/csv', on_click='ignore')
    with st.expander('Measure coverage by service type — all recorded history'):
        coverage = [{'Service type': name, 'Measure': label, 'Reported records': int(group[metric].notna().sum()),
                     'Total records': len(group)}
                    for name, group in panel.groupby('support_type') for metric, label in metrics.items()]
        st.dataframe(pd.DataFrame(coverage), hide_index=True, width='stretch')
        st.caption('Counts describe recorded values across all history, rather than comparable values for the current selection.')
