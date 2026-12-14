"""T-CON: two people posting at the same moment.

Uses real transactions in parallel threads (each thread has its own database
connection), so the row locks in the posting service are really exercised.
"""

import threading

import pytest
from django.db import connections

from apps.inventory import posting
from apps.inventory.constants import DocStatus, Status
from apps.inventory.models import StockDocument

from .inventory_helpers import issue, make_item, make_person, qty, receive

# serialized_rollback restores the seeded reference data (categories, districts…)
# that a transactional test would otherwise flush.
pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _race(doc_ids, user, rounds=1):
    barrier = threading.Barrier(len(doc_ids))
    results = {}

    def worker(doc_id):
        try:
            barrier.wait()
            posting.post(doc_id, user)
            results[doc_id] = "ok"
        except posting.PostingError as exc:
            results[doc_id] = str(exc)
        except Exception as exc:  # noqa: BLE001 - report anything unexpected
            results[doc_id] = f"UNEXPECTED {type(exc).__name__}: {exc}"
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(d,)) for d in doc_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


def test_last_unit_cannot_be_issued_twice(make_user):
    mgr = make_user(username="racer")
    item = make_item()
    receive(mgr, item, n=1)
    docs = [issue(mgr, item, make_person()).pk for _ in range(4)]
    results = _race(docs, mgr)
    assert list(results.values()).count("ok") == 1, results
    assert all(v == "ok" or v.startswith("Only 0") for v in results.values()), results
    assert qty(item, Status.IN_HAND) == 0
    assert StockDocument.objects.filter(status=DocStatus.POSTED, doc_type="ISS").count() == 1


def test_parallel_issues_and_returns_do_not_deadlock(make_user):
    """Opposite movements between the same positions, at the same time."""
    mgr = make_user(username="racer2")
    item, person = make_item(), make_person()
    receive(mgr, item, n=10)
    from apps.inventory import documents
    from apps.inventory.constants import DocType
    from apps.inventory.models import StockPosition

    posting.post(issue(mgr, item, person, n=5).pk, mgr)
    pos = StockPosition.objects.get(item=item, holder=person)
    docs = []
    for i in range(6):
        if i % 2:
            docs.append(issue(mgr, item, person, n=1).pk)
        else:
            ret = documents.create_draft(DocType.RET, mgr, holder=person)
            documents.add_returns(ret, mgr, [("pos", pos.pk, 1, Status.IN_HAND)])
            docs.append(ret.pk)
    results = _race(docs, mgr)
    assert set(results.values()) == {"ok"}, results
    assert qty(item, Status.IN_HAND) + qty(item, Status.ISSUED, person) == 10
    assert qty(item, Status.ISSUED, person) == 5


def test_document_numbers_unique_under_parallel_posting(make_user):
    mgr = make_user(username="racer3")
    item = make_item()
    from apps.inventory import documents
    from apps.inventory.constants import DocType

    drafts = []
    for _ in range(6):
        d = documents.create_draft(DocType.GRN, mgr)
        documents.add_line(d, mgr, item=item, to_status=Status.IN_HAND, qty=1)
        drafts.append(d.pk)
    results = _race(drafts, mgr)
    assert set(results.values()) == {"ok"}, results
    numbers = list(StockDocument.objects.filter(doc_type="GRN").values_list("doc_no", flat=True))
    assert len(numbers) == len(set(numbers)) == 6
    assert sorted(int(n[-6:]) for n in numbers) == list(range(1, 7))
