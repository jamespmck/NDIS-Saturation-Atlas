"""Shared interface colours and explicit chart styles for the public atlas."""

# Good Measure website palette and the two ends of its NDIS map scale.
PAPER = '#FFFFFF'
TINT = '#EDF3FA'
INK = '#071A38'
MUTED = '#324660'
ACCENT = '#123965'
HIGH = '#21659b'
LOW = '#854473'
BORDER = '#657984'
CONTROL = '#FFFFFF'
MEASURE_COLORS = [INK, '#995100', HIGH, LOW]
MEASURE_SHAPES = ['circle', 'square', 'triangle-up', 'diamond']
STATUS_COLORS = {
    'info': {'background':TINT,'ink':INK,'border':ACCENT},
    'warning': {'background':'#FFF4D6','ink':'#704D00','border':'#9A6700'},
    'error': {'background':'#FDECEC','ink':'#8E2020','border':'#B3261E'},
    'success': {'background':'#E8F3EB','ink':'#205B35','border':'#2E7D46'},
}


def chart_theme(chart):
    """Apply readable labels on an explicit white analytical canvas."""
    import altair as alt
    if not isinstance(chart,(alt.VConcatChart,alt.HConcatChart,alt.ConcatChart,alt.FacetChart,alt.RepeatChart)):
        chart=chart.properties(width='container',
                               autosize=alt.AutoSizeParams(type='fit-x',contains='padding',resize=True),
                               padding={'left':8,'right':12,'top':8,'bottom':8})
    return (chart.properties(background='#FFFFFF')
            .configure(font='Segoe UI, system-ui, sans-serif')
            .configure_axis(labelColor=MUTED, titleColor=INK, labelFontSize=12,
                            titleFontSize=12, domainColor=BORDER, tickColor=BORDER,
                            gridColor='#DAE5DF')
            .configure_legend(labelColor=MUTED, titleColor=INK, labelFontSize=12,
                              titleFontSize=12)
            .configure_title(color=INK, fontSize=14, anchor='start')
            .configure_view(stroke=None))


def render_chart(chart, **kwargs):
    """Render the explicit palette without Streamlit replacing chart colours."""
    import altair as alt
    import streamlit as st
    # Vega-Lite cannot fit concatenated views to their container. Give each
    # national panel its own top-level fit-x layout, including labels/padding.
    if isinstance(chart,alt.VConcatChart):
        return [render_chart(panel,**kwargs) for panel in chart.vconcat]
    return st.altair_chart(chart_theme(chart), theme=None, **kwargs)


def _status(kind, message, default_icon, **kwargs):
    import streamlit as st
    kwargs.setdefault('icon',default_icon)
    return getattr(st,kind)(f'{"Information" if kind=="info" else kind.capitalize()}: {message}',**kwargs)


def info(message, **kwargs):
    return _status('info',message,'ℹ️',**kwargs)


def warning(message, **kwargs):
    return _status('warning',message,'⚠️',**kwargs)


def error(message, **kwargs):
    return _status('error',message,'❌',**kwargs)


def success(message, **kwargs):
    return _status('success',message,'✅',**kwargs)
