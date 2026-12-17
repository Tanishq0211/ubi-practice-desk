"""Small, independently structured checks for passage and role selection."""

from backend.retrieval import NO_ANSWER, rank_answer, search_terms


def passage(doc, title, page, text, context="", kind="paragraph", value=None):
    return {
        "document_id": doc, "title": title, "page": page, "text": text,
        "context": context, "kind": kind, "value": value, "bbox": [0.1, 0.1, 0.5, 0.2],
    }


def test_selects_specific_rule_and_keeps_referenced_rules_and_notice():
    items = [
        passage("a", "Cargo Protocol.pdf", 1, "Standard cargo applications must be received within 21 calendar days after arrival.",
                "1.2 Filing requirements", "clause"),
        passage("a", "Cargo Protocol.pdf", 15, "For delayed hazardous cargo, file a claim within 8 business days after scheduled arrival. This overrides Section 01.",
                "15.1 Hazardous cargo exception", "clause"),
        passage("a", "Cargo Protocol.pdf", 7, "Your customs forms must be submitted within 12 hours before departure.",
                "7.2 Customs forms", "clause"),
        passage("b", "Delay advisory notice.pdf", 1, "This notice records the delayed hazardous cargo. It does not modify the filing deadline.",
                "Cargo arrival status"),
    ]
    answer = rank_answer("What is the claim deadline for delayed hazardous cargo? Does the notice set it?", items)
    assert "8 business days" in answer["answer"]
    assert "21 calendar days" in answer["answer"]
    assert "does not modify" in answer["answer"]
    assert "12 hours" not in answer["answer"]
    assert [(item["document_id"], item["page"]) for item in answer["citations"]] == [("a", 15), ("a", 1), ("b", 1)]


def test_links_manufacturer_gstin_only_by_exact_legal_identity():
    items = [
        passage("b", "Copper trade invoice.pdf", 1, "Vendor: Flint Trade", "Supplier", "field:vendor", "Flint Trade"),
        passage("b", "Copper trade invoice.pdf", 1, "GSTIN: TB0001", "Supplier", "field:vendor_gstin", "TB0001"),
        passage("b", "Copper trade invoice.pdf", 1, "Manufacturer: Moor Fabricators", "Manufacturer", "field:manufacturer", "Moor Fabricators"),
        passage("s", "GST register certificate.pdf", 2, "Registered name: Moor Fabricators", "GST registrant", "field:registrant", "Moor Fabricators"),
        passage("s", "GST register certificate.pdf", 2, "GSTIN: MT8889", "GST registrant", "field:registrant_gstin", "MT8889"),
        passage("x", "GST certificate.pdf", 1, "Registered name: Moor Fabricators Export", "GST registrant", "field:registrant", "Moor Fabricators Export"),
        passage("x", "GST certificate.pdf", 1, "GSTIN: MF0001", "GST registrant", "field:registrant_gstin", "MF0001"),
    ]
    query = "Who supplied our copper, who manufactured it, and what GSTIN belongs to the manufacturer?"
    answer = rank_answer(query, items)
    for supported in ("Flint Trade", "Moor Fabricators", "MT8889"):
        assert supported in answer["answer"]
    for unsupported in ("TB0001", "MF0001"):
        assert unsupported not in answer["answer"]
    assert {item["document_id"] for item in answer["citations"]} == {"b", "s"}
    no_match = rank_answer("What GSTIN belongs to the copper manufacturer?", items[:3] + items[-2:])
    assert no_match == {"answer": NO_ANSWER, "citations": []}


def test_compound_product_names_do_not_mislabel_suppliers():
    items = [
        passage("b", "materials.pdf", 1, "Supplier: Acme Foundry", "Supply account", "field:vendor", "Acme Foundry"),
        passage("b", "materials.pdf", 1, "Steel flat bar", "Material", "row"),
        passage("s", "work clothes.pdf", 1, "Supplier: Berg Workwear", "Suppliers", "field:vendor", "Berg Workwear"),
        passage("s", "work clothes.pdf", 1, "Steel-toe boots", "Products", "row"),
    ]
    assert "Berg Workwear" not in rank_answer("Who supplied the steel?", items)["answer"]
    result = rank_answer("Who supplied steel and shoes?", items)
    assert "Acme Foundry" in result["answer"]
    assert "Berg Workwear" in result["answer"]


def test_no_answer_for_unsupported_subject_and_identifier():
    items = [passage("c", "Shipping agreement", 4, "Submit missing carton claims within 48 hours after arrival.")]
    for query in ("What power does the flux capacitor require?", "What is the cutoff for ticket WXT-452?",
                  "What is the warranty deadline for the carton?"):
        assert rank_answer(query, items) == {"answer": NO_ANSWER, "citations": []}


def test_exact_identifier_snippets_and_bounded_query_expansion():
    items = [
        passage("b", "Digital register.pdf", 4, "FX-771 | art paper | 12.00 USD", "Domestic purchase register", "row"),
        passage("b", "Digital register.pdf", 5, "FX-772 | printer ink | 17.00 USD", "Foreign purchase register", "row"),
    ]
    result = rank_answer("Find FX-772", items)
    assert [item["page"] for item in result["citations"]] == [5]
    terms = search_terms("Which deadline applies to refrigerated deliveries?")
    assert {"deadline", "within", "cold-chain", "delivery"} <= set(terms)
    assert len(search_terms(" ".join(f"term{i}" for i in range(100)))) == 40


def test_credit_note_reference_preserves_document_role():
    items = [
        passage("b", "Supply contract.pdf", 1, "Original invoice: SB-821",
                "Initial supply", "field:original_invoice", "SB-821"),
        passage("c", "Credit note.pdf", 1, "Original invoice: OL-972",
                "Price adjustment", "field:original_invoice", "OL-972"),
    ]
    answer = rank_answer("Which original invoice did the credit note amend?", items)
    assert "OL-972" in answer["answer"]
    assert "SB-821" not in answer["answer"]
    assert answer["citations"][0]["document_id"] == "c"
