"""Discussion views must preserve history and never manufacture engineering state."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import dashboard_sections as ds


def test_question_update_preserves_original_escaped_history():
    text = ds.questions([{'id':'Q1','title':'Old','question':'Old <limit>','numbers':'10 > 9',
                          'dashboard':{'status':'Recalculate','title':'New question','question':'Investigate first',
                                       'why':'New battery','next':'Agent checks','options':[]}}])
    assert 'Recalculate' in text and 'New question' in text
    assert 'Old &lt;limit&gt;' in text and '10 &gt; 9' in text
    assert '<limit>' not in text and '<input' not in text


def test_requirements_precede_sketch_and_have_provenance():
    text = ds.architecture({'requirements':[{'group':'Core','items':[{
        'id':'R1','text':'8 MB <minimum>','detail':'Working memory','source':'Owner message','status':'Required'}]}],
        'steps':[], 'sources':[]})
    assert text.index('8 MB &lt;minimum&gt;') < text.index('id="architecture-sketch"')
    assert 'Owner message' in text and 'not built or tested' in text
    assert 'Functional connections only' in text and 'data-sketch-stage="5"' in text


def test_missing_progress_and_ledger_do_not_imply_completion():
    assert 'No current layout progress report' in ds.routing(None)
    assert 'No checkpoint ledger' in ds.revisions(None)
    assert 'No package is certified or uploaded' in ds.exports()


def test_revision_events_share_a_checkpoint_without_hiding_history():
    ledger = {'entries': [
        {'date': '2026-09-30', 'title': 'r8.0 target planning', 'tag': 'pcb', 'commit': 'abc'},
        {'date': '2026-09-29', 'title': 'r7.3 placed board checkpoint', 'tag': 'pcb', 'commit': 'abc'}]}
    rows = ds.revision_rows(ledger, [{'revision': 'r8.0', 'date': '2026-09-30', 'summary': 'Intent only'}])
    assert [r['title'] for r in rows] == ['r8.0 target planning', 'r7.3 placed board checkpoint']
    assert rows[0]['intent']['revision'] == 'r8.0' and 'intent' not in rows[1]
    assert 'intent' not in ledger['entries'][0]       # merging must not mutate the source ledger


def test_selected_battery_links_name_no_part_and_no_seller():
    # The link labels are fixed text shown for ANY selected battery: they must not name one part or one seller.
    j = {'selection': {'variant': 'V1', 'note': 'chosen', 'order_url': 'https://example.invalid/order',
                       'datasheet': 'https://example.invalid/ds.pdf', 'smallest_note': 's', 'source_note': 'n'},
         'candidates': [{'variant': 'V1', 'name': 'Example cell 1000 mAh', 'capacity': '1000 mAh', 'size': '40 x 30 x 5',
                         'voltage': '3.7 V', 'current': '1 A', 'temperature': 'NTC', 'connection': 'leads',
                         'tradeoff': 'none', 'open': 'nothing'}],
         'power_note': 'p', 'next': ['a']}
    text = ds.battery_section(j)
    assert 'Example cell 1000 mAh' in text and 'https://example.invalid/order' in text
    assert 'Order page for this exact variant' in text and 'Datasheet of this exact variant' in text
    fixed = text.replace('Example cell 1000 mAh', '')
    assert not any(ch.isdigit() for ch in fixed.split('<p><a href')[1].split('</p>')[0]
                   .replace('https://example.invalid/order', '').replace('https://example.invalid/ds.pdf', ''))
