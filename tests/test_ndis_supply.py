import pandas as pd
from ndis_data import load_canonical
from ndis_supply import supply_signals, support_evidence, _payment_breakdowns


def test_supply_flags_keep_missing_dimensions_explicit():
    frame,_=load_canonical()
    signals=supply_signals(frame)
    assert len(signals)==80
    assert signals['Observed flags'].between(0,3).all()
    assert signals['Quality'].eq('Not measured').all()
    assert signals['Workforce capability'].eq('Not measured').all()
    # No inference about competition can be manufactured from provider count.
    if signals['Top-ten payment share (%)'].isna().all():
        assert signals['Competition signal'].eq('Not yet available').all()


def test_context_uses_disjoint_raw_source_slices():
    evidence=support_evidence('ACT',pd.Timestamp('2026-06-30'))
    assert not evidence['Funded plans by age band'].empty
    assert not evidence['Funded plans by primary disability group'].empty
    assert 'ALL' not in evidence['Funded plans by age band']['Group'].tolist()
    payments=evidence['Payments by support class (preceding 12 months)']
    assert not payments['Support class'].duplicated().any()
    value_column=next(c for c in payments if c.startswith('Payments (AUD'))
    assert payments[value_column].sum()>0


def test_published_context_does_not_depend_on_raw_files(monkeypatch):
    import ndis_supply
    def fail_raw(*args,**kwargs):raise AssertionError('Published app must not need raw files')
    monkeypatch.setattr(ndis_supply,'_source',fail_raw)
    assert not support_evidence('ACT','2026-06-30')['Funded plans by age band'].empty


def _payment_rows():
    base = {'RsdsInStateCd': 'ACT', 'RsdsInSrvcDstrctNm': 'ACT', 'NDISDsbltyGrpNm': 'ALL', 'NDIAAgeBnd': 'ALL', 'SuppItemDesc': 'Item'}
    return pd.DataFrame([
        {**base, 'SuppClass': 'Core', 'SuppCatNm': 'Daily Activities', 'SuppItemNmbr': 'item1', 'PmtAmt': '100'},
        {**base, 'SuppClass': 'Core', 'SuppCatNm': 'Daily Activities', 'SuppItemNmbr': 'item2', 'PmtAmt': None},
        {**base, 'SuppClass': 'Capacity Building', 'SuppCatNm': 'Support Coordination', 'SuppItemNmbr': 'item3', 'PmtAmt': '20'},
        {**base, 'SuppClass': 'Capital', 'SuppCatNm': 'Assistive Technology', 'SuppItemNmbr': 'item4', 'PmtAmt': None},
    ])


def test_category_item_sums_preserve_suppression_and_exclude_dimension_subtotals():
    rows = _payment_rows()
    extra = rows.iloc[[0]].copy()
    extra['NDIAAgeBnd'] = '25 to 34'
    extra['PmtAmt'] = '9999'
    rows = pd.concat([rows, extra], ignore_index=True)
    tables = _payment_breakdowns(rows, 'ACT', '2026-06-30')
    categories = tables['Payments by support category (preceding 12 months)'].set_index('Support category')
    assert categories.loc['Daily Activities', 'Payments (AUD, reported items)'] == 100
    assert categories.loc['Daily Activities', 'Suppressed items'] == 1
    assert categories.loc['Support Coordination', 'Payments (AUD, reported items)'] == 20
    assert pd.isna(categories.loc['Assistive Technology', 'Payments (AUD, reported items)'])
    assert categories.Basis.str.contains('lower bound').all()
    classes = tables['Payments by support class (preceding 12 months)']
    assert set(classes['Support class']) == {'Core', 'Capacity Building', 'Capital'}


def test_duplicate_payment_items_do_not_manufacture_category_totals():
    rows = _payment_rows()
    rows = pd.concat([rows, rows.iloc[[0]]], ignore_index=True)
    tables = _payment_breakdowns(rows, 'ACT', '2026-06-30')
    assert tables['Payments by support category (preceding 12 months)'].empty
    assert tables['Payments by support class (preceding 12 months)'].empty


def test_published_category_subtotals_are_used_without_adding_item_rows():
    rows = _payment_rows()
    subtotal = rows.iloc[[2]].copy()
    subtotal['SuppItemNmbr'] = 'ALL'
    subtotal['SuppItemDesc'] = 'ALL'
    subtotal['PmtAmt'] = '500'
    tables = _payment_breakdowns(pd.concat([rows, subtotal], ignore_index=True), 'ACT', '2026-06-30')
    categories = tables['Payments by support category (preceding 12 months)']
    assert categories['Payments (AUD)'].tolist() == [500]
    assert categories['Support category'].tolist() == ['Support Coordination']
    ambiguous = _payment_breakdowns(pd.concat([rows, subtotal, subtotal], ignore_index=True), 'ACT', '2026-06-30')
    assert ambiguous['Payments by support category (preceding 12 months)'].empty


def test_all_state_slice_is_not_added_to_state_rows_and_ambiguous_states_are_withheld():
    all_states = _payment_rows()
    all_states['RsdsInStateCd'] = 'ALL'
    other = _payment_rows()
    other['RsdsInStateCd'] = 'NSW'
    other['PmtAmt'] = '9999'
    combined = pd.concat([all_states, other], ignore_index=True)
    result = _payment_breakdowns(combined, 'ACT', '2026-06-30')['Payments by support category (preceding 12 months)']
    assert result['Payments (AUD, reported items)'].sum() == 120
    ambiguous = pd.concat([_payment_rows(), other], ignore_index=True)
    assert _payment_breakdowns(ambiguous, 'ACT', '2026-06-30')['Payments by support category (preceding 12 months)'].empty


def test_self_managed_label_is_valid_in_distinct_support_categories():
    rows = _payment_rows().iloc[[0, 2]].copy()
    rows['SuppItemNmbr'] = 'Self Managed'
    table = _payment_breakdowns(rows, 'ACT', '2026-06-30')['Payments by support category (preceding 12 months)']
    assert len(table) == 2
    assert table['Payments (AUD, reported items)'].sum() == 120
