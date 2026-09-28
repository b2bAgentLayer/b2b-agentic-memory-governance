from mgl import utility


def test_nonzero_access_uses_full_weighted_formula():
    """Regression guard: access_count > 0 must still use the original
    three-term weighted formula, unaffected by the zero-access rescale."""
    access_count, n_max, max_sim, text = 5, 10, 0.2, "Acme renewal notes and terms " * 5
    u_ret = utility.retrieval_utility(access_count, n_max)
    u_uniq = utility.uniqueness_utility(max_sim)
    u_inf = utility.informativeness_utility(text)
    expected = max(0.0, min(1.0, 0.4 * u_ret + 0.3 * u_uniq + 0.3 * u_inf))

    result = utility.utility_score(access_count, n_max, max_sim, text)
    assert abs(result - expected) < 1e-9


def test_zero_access_rescales_instead_of_capping():
    """With access_count=0, retrieval_utility is always exactly 0 - the
    result must be a rescale of the other two proxies (dividing by their
    combined weight), not the old formula's silent 0.6 cap."""
    max_sim, text = 0.1, "Acme renewal notes and terms " * 6
    u_uniq = utility.uniqueness_utility(max_sim)
    u_inf = utility.informativeness_utility(text)
    old_capped = 0.3 * u_uniq + 0.3 * u_inf
    expected_rescaled = max(0.0, min(1.0, (0.3 * u_uniq + 0.3 * u_inf) / 0.6))

    result = utility.utility_score(0, 10, max_sim, text)
    assert abs(result - expected_rescaled) < 1e-9
    assert result >= old_capped  # rescaling only ever raises the estimate


def test_zero_access_record_can_reach_high_utility_quadrant():
    """Regression test for the write-time utility ceiling bug: a brand-new
    record with genuinely unique, informative content used to be
    mathematically incapable of reaching the >=0.6 high-utility quadrant
    (MASK/ENCRYPT), because u_ret's guaranteed-0 value at access_count=0
    capped the total at exactly 0.3 + 0.3 = 0.6, reachable only at the
    unattainable extreme of both other proxies being simultaneously
    perfect. This content is clearly unique and informative but was stuck
    under that cap - it must now clear the high-utility threshold."""
    generic_words = ["note"] * 33
    specific_words = ["Acme"] * 7
    text = " ".join(generic_words + specific_words)  # 40 words, 7 "specific" tokens

    old_capped_estimate = 0.3 * utility.uniqueness_utility(0.0) + 0.3 * utility.informativeness_utility(text)
    assert old_capped_estimate < 0.6  # would have been stuck below the high-utility quadrant

    result = utility.utility_score(access_count=0, n_max=5, max_similarity_to_store=0.0, text=text)
    assert result >= 0.6
