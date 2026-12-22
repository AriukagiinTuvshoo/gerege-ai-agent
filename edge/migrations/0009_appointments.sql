CREATE TABLE IF NOT EXISTS appointments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  page_id TEXT NOT NULL REFERENCES shops(id),
  customer_name TEXT NOT NULL CHECK(length(customer_name) BETWEEN 1 AND 120),
  customer_phone TEXT NOT NULL CHECK(length(customer_phone) BETWEEN 1 AND 32),
  service_name TEXT NOT NULL CHECK(length(service_name) BETWEEN 1 AND 160),
  appointment_date TEXT NOT NULL CHECK(length(appointment_date)=10 AND date(appointment_date, '+0 days') IS appointment_date),
  appointment_time TEXT NOT NULL CHECK(appointment_time GLOB '[0-2][0-9]:[0-5][0-9]' AND appointment_time < '24:00'),
  notes TEXT NOT NULL DEFAULT '' CHECK(length(notes)<=1500),
  status TEXT NOT NULL DEFAULT 'CONFIRMED' CHECK(status IN ('CONFIRMED','COMPLETED','CANCELLED')),
  channel TEXT NOT NULL DEFAULT 'dashboard',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS one_confirmed_slot
  ON appointments(page_id,appointment_date,appointment_time) WHERE status='CONFIRMED';
CREATE INDEX IF NOT EXISTS appointments_by_shop ON appointments(page_id,appointment_date,appointment_time,id);
