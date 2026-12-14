"""Small browser behaviours for native analytical controls and chart scrolling."""
import streamlit as st


_JS = '''
export default function({data}) {
  const atlas = data && data.kind === 'Atlas';
  const media = window.matchMedia('(max-width: 900px)');
  let disclosure = null;
  let pinned = null;
  const expand = value => {
    if (disclosure && disclosure.open !== value) disclosure.querySelector('summary')?.click();
  };
  // Match the map's CSS container query, which can differ from the viewport
  // when the page is padded or embedded. Respect manual toggles between breaks.
  const setLayout = compact => {
    if (!disclosure) return;
    const layout = compact ? 'compact' : 'wide';
    if (disclosure.dataset.atlasResponsive === layout) return;
    disclosure.dataset.atlasResponsive = layout;
    expand(!compact);
  };
  const mapResize = atlas && new ResizeObserver(entries => {
    const width = entries[0].contentRect.width;
    if (width > 0) setLayout(width <= 700);
  });
  const update = () => {
    const canvas = document.querySelector(atlas ? '.atlas-frame' : '.st-key-analysis_canvas');
    if (!canvas) return;
    const next = canvas.querySelector('details');
    if (next && next !== disclosure) {
      disclosure = next;
      if (atlas) {
        mapResize.disconnect();
        mapResize.observe(canvas);
      } else setLayout(media.matches);
    }
    const scroll = canvas.querySelector('.st-key-ranking_scroll');
    if (scroll) {
      scroll.tabIndex = 0;
      scroll.setAttribute('role', 'region');
      scroll.setAttribute('aria-label', 'All-area ranking. Scroll to explore; exact values follow.');
      const area = data && data.area;
      if (area === 'All areas') delete scroll.dataset.atlasPinned;
      if (area && area !== 'All areas' && pinned !== area && scroll.dataset.atlasPinned !== area) {
        const marks = scroll.querySelectorAll('[aria-label]');
        const mark = Array.from(marks).find(el => (el.getAttribute('aria-label') || '').includes('Area: ' + area + ';'));
        if (mark) {
          scroll.scrollTop += mark.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 100;
          pinned = area;
          scroll.dataset.atlasPinned = area;
        }
      }
    }
  };
  const resize = () => setLayout(media.matches);
  const observer = new MutationObserver(update);
  observer.observe(document.body, {childList: true, subtree: true});
  if (!atlas) media.addEventListener('change', resize);
  update();
  return () => {
    observer.disconnect();
    if (atlas) mapResize.disconnect();
    else media.removeEventListener('change', resize);
  };
}
'''


def responsive_canvas(area=None,kind=None):
    # Register against the active runtime (also supports independent AppTest runs).
    behaviour=st.components.v2.component('atlas_canvas_behaviour',js=_JS)
    behaviour(data={'area':area,'kind':kind},key='canvas_behaviour')
