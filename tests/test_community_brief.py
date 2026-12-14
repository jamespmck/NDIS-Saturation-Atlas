from urllib.parse import parse_qs, urlsplit
import re

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from ndis_community import community_brief
from ndis_explorer import METRICS, prepare_panel, ranking_data


AREA='South Western Sydney'
QUARTER='FY2026-27 Q1'


@pytest.fixture(scope='module')
def panel():
    return prepare_panel(pd.read_csv('data/published/master_ndis_service_area_support_quarter.csv',low_memory=False))


def test_brief_retains_exact_scope_and_partial_payments(panel):
    text,html=community_brief(panel,AREA,'Support coordination',QUARTER,'Remoteness mean',METRICS)
    for output in [text,html]:
        assert AREA in output and 'Support coordination' in output and 'NSW' in output
        assert '01 Oct 2025 to 30 Sep 2026' in output
        assert 'at least $52,684,000' in output and 'one item row was suppressed' in output
        assert 'Unavailable for this snapshot' in output and '30 Jun 2026' in output
        assert '$88,000' not in output and 'relative difference' not in output
        assert 'Review date' in output and 'consent' in output


def test_comparison_matches_displayed_ranking_and_only_selected_metric(panel):
    measure='mean_plan_utilisation'
    ranked=ranking_data(panel,'All supports',QUARTER,measure,'Remoteness mean')
    row=ranked.loc[ranked.ndis_service_area.eq(AREA)].iloc[0]
    text,_=community_brief(panel,AREA,'All supports',QUARTER,'Remoteness mean',[measure])
    assert f'{row.value:.2f}%' in text and f'{row.benchmark_value:.2f}%' in text
    assert f'{row.value-row.benchmark_value:+.2f} percentage points' in text
    assert f'{row.benchmark_gap_pct:+.1f}% relative difference' in text
    assert f'{row.benchmark_peer_count} comparable areas' in text and 'Major Cities' in text
    assert 'Mean plan funding' not in text


def test_exact_service_and_historical_provider_basis(panel):
    text,_=community_brief(panel,AREA,'Support coordination','FY2025-26 Q4','National mean',METRICS)
    assert 'mean of ' in text and 'comparable local provider rates' in text
    assert 'six months' in text and 'all management types' in text
    assert 'annualised' not in text
    text,_=community_brief(panel,AREA,'Psychology',QUARTER,'National mean',METRICS)
    assert 'at least $24,695,000' in text and '8 item rows' in text
    assert 'annualised' not in text and 'relative difference' not in text


def test_rejects_duplicate_and_national_rows_and_ignores_estimates(panel):
    key=(AREA,'All supports',QUARTER,'National mean',['mean_plan_utilisation'])
    local=panel.loc[panel.ndis_service_area.eq(AREA)&panel.quarter.eq(QUARTER)&panel.support_type.eq('All supports')]
    with pytest.raises(ValueError):
        community_brief(pd.concat([panel,local]),*key)
    with pytest.raises(ValueError):
        community_brief(panel,'Australia',*key[1:])
    mixed=pd.concat([panel.assign(kind='Actual'),local.assign(kind='Projection',mean_plan_utilisation=999)])
    assert community_brief(mixed,*key)==community_brief(panel,*key)


def test_missing_and_zero_are_distinct_and_unverified_values_are_withheld(panel):
    selection=panel.loc[panel.ndis_service_area.eq(AREA)&panel.quarter.eq(QUARTER)&panel.support_type.eq('All supports')].copy()
    key=(AREA,'All supports',QUARTER,'National mean',['mean_plan_utilisation'])
    selection['mean_plan_utilisation']=0.
    text,_=community_brief(selection,*key)
    assert '0.00%' in text and 'No compatible positive reference' in text
    selection['mean_plan_utilisation_source']='inherited_seed_unverified'
    text,_=community_brief(selection,*key)
    assert 'unverified' in text and '0.00%' not in text
    selection['source_period_end_date']='2026-06-30'
    with pytest.raises(ValueError,match='source period'):
        community_brief(selection,*key)


@pytest.mark.parametrize('view',['Service Area Trends','Service Area Ranking'])
def test_scoped_download_and_data_link(view):
    app=AppTest.from_file('app/ndis_service_area_dashboard.py',default_timeout=90)
    app.query_params.update(view=view,service_area=AREA,support_type='Psychology',quarter=QUARTER)
    app.run()
    assert not app.exception
    brief=next(e for e in app.expander if e.label=='Community and advocacy brief')
    assert 'at least $24,695,000' in brief.code[0].value
    assert len(brief.get('download_button'))==2
    link=next(item.value for item in brief.markdown if 'Check the source record' in item.value)
    query=parse_qs(urlsplit(re.search('href="([^"]+)"',link).group(1).replace('&amp;','&')).query)
    assert query['view']==['Data'] and query['support_type']==['Psychology']
    assert query['quarter']==[QUARTER] and query['service_area']==[AREA]
