PRAGMA foreign_keys=ON;
CREATE TABLE database_metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE regions(region_id TEXT PRIMARY KEY, name TEXT NOT NULL, library TEXT NOT NULL);
CREATE TABLE scenarios(region_id TEXT REFERENCES regions, year INTEGER, scenario_id TEXT UNIQUE, usd_per_eur REAL, PRIMARY KEY(region_id,year));
CREATE TABLE commodities(commodity_id TEXT PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE data_sources(source_id TEXT PRIMARY KEY, workbook TEXT, sheet TEXT, cell TEXT, source_hash TEXT, raw_json TEXT, UNIQUE(workbook,sheet,cell));
CREATE TABLE economic_prices(price_id TEXT PRIMARY KEY, region_id TEXT, year INTEGER,
 commodity_id TEXT REFERENCES commodities, source_type TEXT, variant TEXT, value REAL NOT NULL CHECK(value>=0),
 currency TEXT, unit TEXT, source_id TEXT REFERENCES data_sources,
 FOREIGN KEY(region_id,year) REFERENCES scenarios);
CREATE INDEX find_price ON economic_prices(region_id,year,commodity_id);
CREATE TABLE data_quality(price_id TEXT PRIMARY KEY REFERENCES economic_prices,matrix TEXT,
 R INTEGER,C INTEGER,T INTEGER,G INTEGER,S INTEGER,B INTEGER,unknown TEXT,reason TEXT);
CREATE TABLE price_uncertainty(price_id TEXT PRIMARY KEY REFERENCES economic_prices,baseline_statistic TEXT,
 distribution TEXT,calibration_status TEXT,mean REAL,median REAL,std REAL,cv REAL,log_mu REAL,log_sigma REAL,
 gsd REAL,p05 REAL,p50 REAL,p95 REAL,minimum REAL,maximum REAL);
CREATE TABLE uncertainty_components(price_id TEXT REFERENCES economic_prices,component TEXT,
 log_sigma REAL,method TEXT,shared_factor_id TEXT,PRIMARY KEY(price_id,component));
CREATE INDEX shared ON uncertainty_components(shared_factor_id);
CREATE TABLE calibration_models(model TEXT PRIMARY KEY,n INTEGER,areas INTEGER,used INTEGER,mdape REAL,mape REAL,log_bias REAL,rmse_log REAL);
CREATE TABLE validation_results(model TEXT REFERENCES calibration_models,area TEXT,actual REAL,predicted REAL,log_error REAL,PRIMARY KEY(model,area));
CREATE VIEW prices AS SELECT p.*,r.name AS region,c.name AS commodity,u.baseline_statistic,u.distribution,u.calibration_status,
 u.mean,u.median,u.std,u.cv,u.log_mu,u.log_sigma,u.gsd,u.p05,u.p50,u.p95,u.minimum,u.maximum,
 q.matrix,q.R,q.C,q.T,q.G,q.S,q.B,q.unknown,q.reason,d.sheet,d.cell,d.workbook,s.usd_per_eur
 FROM economic_prices p JOIN regions r USING(region_id) JOIN commodities c USING(commodity_id)
 JOIN price_uncertainty u USING(price_id) JOIN data_quality q USING(price_id)
 JOIN data_sources d USING(source_id) JOIN scenarios s USING(region_id,year);
