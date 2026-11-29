-- SLA rules are data, so a threshold change needs no deploy.
INSERT INTO sla_rules (name, workflow_type, threshold_minutes, severity) VALUES
    ('kyc-verification-4h',     'kyc_verification', 240,  'warning'),
    ('refund-approval-2h',      'refund_approval',  120,  'critical'),
    ('order-dispatch-90m',      'order_dispatch',    90,  'warning'),
    ('complaint-response-24h',  'complaint',       1440,  'warning'),
    ('fraud-review-30m',        'fraud_review',      30,  'critical');

-- Open workflows spread across ages: some already past their deadline, so the
-- SLA engine has real breaches to find on its very first tick.
INSERT INTO workflows (workflow_type, reference, status, assigned_to, created_at, closed_at)
SELECT
    t.wtype,
    upper(left(t.wtype, 3)) || '-' || lpad(g::text, 6, '0'),
    CASE WHEN g % 4 = 0 THEN 'closed' ELSE 'open' END,
    'agent' || (1 + g % 12),
    now() - ((g * 13) % 2000 || ' minutes')::interval,
    CASE WHEN g % 4 = 0 THEN now() - ((g * 5) % 300 || ' minutes')::interval END
FROM generate_series(1, 120) g
CROSS JOIN (VALUES ('kyc_verification'), ('refund_approval'), ('order_dispatch'),
                   ('complaint'), ('fraud_review')) AS t(wtype);

ANALYZE;
