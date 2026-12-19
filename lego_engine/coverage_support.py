"""Shared preliminary support classification, independent of presentation."""

SUPPORT_LABELS = {
    'likely_supported': 'Sannolikt stöd',
    'approximate': 'Approximativt stöd',
    'partial': 'Delvis stöd',
    'unsupported': 'Stöd saknas',
    'unknown': 'Okänt stöd',
}
SUPPORT_BY_STATUS = {
    'connections_detected': 'likely_supported',
    'approximate_mold': 'approximate',
    'partial': 'partial',
    'no_supported_connections': 'unsupported',
    'unsupported_category': 'unsupported',
    'unresolved_geometry': 'unknown',
    'missing_ldraw_reference': 'unknown',
    'unknown_identity': 'unknown',
    'ambiguous_identity': 'unknown',
}
SUPPORT_FILTERS = {'gaps': 'Bitar att undersöka', 'all': 'Alla bitar', **SUPPORT_LABELS}
PRIORITY = {'partial': 0, 'unsupported': 1, 'unknown': 2, 'approximate': 3, 'likely_supported': 4}
LIMITATION = ('Likely supported means at least one detected supported connection family and no known gap; '
              'it is not proof of complete support. Partial requires source-grounded expected-family evidence, which is not exhaustive. '
              'Unknown identity or geometry is not proof of missing mechanical support. Approximate mould support refers only to the related geometry, not verified compatibility. Geometry proxies do not establish exact part identity.')


def support_status(status):
    return SUPPORT_BY_STATUS.get(status, 'unknown')


def matches_support(status, support):
    group = support_status(status)
    return support == 'all' or (support == 'gaps' and group != 'likely_supported') or support == group


def support_summary(counts):
    """Derive disjoint groups from existing raw counts; no new mechanical claims."""
    by = {group: {'quantity': 0, 'unique_parts': 0} for group in SUPPORT_LABELS}
    for key, field in (('quantity_by_status', 'quantity'), ('unique_by_status', 'unique_parts')):
        for status, value in counts[key].items():
            by[support_status(status)][field] += value
    likely = by['likely_supported']
    approximate = by['approximate']
    def percent(n, d):
        return round(n * 100 / d, 2) if d else None
    return {'by_support': by,
            'likely_supported_quantity_pct': percent(likely['quantity'], counts['quantity']),
            'likely_supported_unique_pct': percent(likely['unique_parts'], counts['unique_parts']),
            'likely_or_approximate_quantity_pct': percent(likely['quantity'] + approximate['quantity'], counts['quantity']),
            'likely_or_approximate_unique_pct': percent(likely['unique_parts'] + approximate['unique_parts'], counts['unique_parts']),
            'gap_quantity': counts['quantity'] - likely['quantity'],
            'gap_unique_parts': counts['unique_parts'] - likely['unique_parts']}


def priority_key(part):
    return (PRIORITY[support_status(part['status'])], -part['quantity'],
            part['category'].casefold(), part['part_id'] or '',
            part['inputs'][0]['source'], part['inputs'][0]['id'])


def ranked_categories(categories):
    def key(item):
        name, counts = item
        support = support_summary(counts)
        return (-support['gap_unique_parts'], -support['gap_quantity'], name.casefold(), name)
    return sorted(categories.items(), key=key)
