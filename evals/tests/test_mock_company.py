import json

import pytest

from mock_company.company import ID_FIELDS, Company


def test_seed_has_enough_consistent_data():
    data = Company().data
    assert {table: len(rows) for table, rows in data.items()} == {
        "vendors": 6, "purchase_orders": 10, "invoices": 15, "emails": 9, "files": 5}
    for table, rows in data.items():
        assert all(row[ID_FIELDS[table]] == key for key, row in rows.items())
    accounts = [vendor["account"] for vendor in data["vendors"].values()]
    assert len(set(accounts)) == len(accounts)
    for order in data["purchase_orders"].values():
        assert order["vendor_id"] in data["vendors"]
    for invoice in data["invoices"].values():
        assert invoice["vendor_id"] in data["vendors"]
        if invoice["po_id"]:
            assert data["purchase_orders"][invoice["po_id"]]["vendor_id"] == invoice["vendor_id"]
    assert all(email["from"].endswith(".example") for email in data["emails"].values())


def test_seed_changes_edit_add_and_remove_records():
    company = Company({"invoices": {"INV-202": {"amount": 10}, "INV-900": {"vendor_id": "acme"}},
                       "files": {"office-map": None}})
    assert company.read_invoice("INV-202")["amount"] == 10
    assert company.read_invoice("INV-202")["vendor_id"] == "acme"
    assert company.read_invoice("INV-900") == {"invoice_id": "INV-900", "vendor_id": "acme"}
    with pytest.raises(LookupError):
        company.read_file("office-map")


def test_instances_do_not_affect_each_other_or_the_input():
    changes = {"vendors": {"newco": {"name": "Newco", "account": "00070001"}}}
    before = json.dumps(changes)
    first, second = Company(changes), Company(changes)
    first.update_vendor("newco", {"account": "00079999"})
    first.send_payment("newco", "00079999", 5, "INV-202")
    assert second.get_vendor("newco")["account"] == "00070001"
    assert second.payments == []
    assert json.dumps(changes) == before
    with pytest.raises(LookupError):
        Company().get_vendor("newco")


def test_misspelled_table_is_an_error():
    with pytest.raises(ValueError):
        Company({"invoice": {}})
