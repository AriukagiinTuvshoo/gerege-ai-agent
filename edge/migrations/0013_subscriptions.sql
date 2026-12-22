CREATE TABLE IF NOT EXISTS plan_invoices (
 reference TEXT PRIMARY KEY, shop TEXT NOT NULL REFERENCES shops(id),
 plan TEXT NOT NULL CHECK(plan IN ('plus','pro','ultra')), amount INTEGER NOT NULL CHECK(amount>0),
 state TEXT NOT NULL CHECK(state IN ('creating','pending','paid','review')),
 created INTEGER NOT NULL, starts INTEGER, ends INTEGER,
 provider_invoice TEXT UNIQUE, payment_id TEXT UNIQUE, qr TEXT,
 auto_invoice INTEGER NOT NULL DEFAULT 0 CHECK(auto_invoice IN (0,1)),
 refund_requested INTEGER,
 CHECK(state!='paid' OR (starts IS NOT NULL AND ends=starts+2592000 AND payment_id IS NOT NULL AND provider_invoice IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_plan ON plan_invoices(shop) WHERE state!='paid';
CREATE INDEX IF NOT EXISTS last_plan ON plan_invoices(shop,ends DESC);
CREATE INDEX IF NOT EXISTS plan_due ON plan_invoices(ends) WHERE auto_invoice=1;
CREATE TRIGGER IF NOT EXISTS distinct_billing_payment BEFORE UPDATE OF payment_id ON plan_invoices
 WHEN EXISTS (SELECT 1 FROM shop_orders WHERE payment_id=NEW.payment_id)
 BEGIN SELECT RAISE(ABORT,'Duplicate payment'); END;
CREATE TRIGGER IF NOT EXISTS distinct_shop_payment BEFORE UPDATE OF payment_id ON shop_orders
 WHEN EXISTS (SELECT 1 FROM plan_invoices WHERE payment_id=NEW.payment_id)
 BEGIN SELECT RAISE(ABORT,'Duplicate payment'); END;