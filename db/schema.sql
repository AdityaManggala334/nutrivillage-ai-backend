-- NutriVillage AI — Skema Basis Data (MySQL 8 / TiDB)
--
-- DIHASILKAN OTOMATIS dari model SQLAlchemy (scripts/export_schema.py).
-- Jangan diedit manual; ubah model di app/models/ lalu jalankan ulang skrip.
--
-- Sumber acuan: SKPL V4 Final (PDM Tabel 6.3-6.24) + ekstensi aplikasi web.


CREATE TABLE anthropometry_standards (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	index_name VARCHAR(10) NOT NULL, 
	sex VARCHAR(2) NOT NULL, 
	age_month NUMERIC(6, 1) NOT NULL, 
	minus3sd NUMERIC(7, 2) NOT NULL, 
	minus2sd NUMERIC(7, 2) NOT NULL, 
	minus1sd NUMERIC(7, 2) NOT NULL, 
	median NUMERIC(7, 2) NOT NULL, 
	plus1sd NUMERIC(7, 2) NOT NULL, 
	plus2sd NUMERIC(7, 2) NOT NULL, 
	plus3sd NUMERIC(7, 2) NOT NULL, 
	source VARCHAR(150) NOT NULL DEFAULT 'Permenkes 2/2020', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_anthro_point UNIQUE (index_name, sex, age_month)
);

CREATE INDEX ix_anthro_lookup ON anthropometry_standards (index_name, sex, age_month);

CREATE TABLE articles (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(64), 
	title VARCHAR(200) NOT NULL, 
	excerpt VARCHAR(255) NOT NULL, 
	category ENUM('Gizi Dasar','Pangan Lokal','Tips Hemat','Kesehatan') NOT NULL, 
	read_minutes INTEGER NOT NULL DEFAULT '3', 
	body JSON NOT NULL, 
	status VARCHAR(12) NOT NULL DEFAULT 'published', 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (code)
);

CREATE TABLE budget_policies (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	scope VARCHAR(50) NOT NULL, 
	label VARCHAR(120) NOT NULL, 
	amount_per_portion NUMERIC(12, 2), 
	source VARCHAR(255), 
	verified BOOL NOT NULL, 
	effective_date DATE, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_budget_policies_scope ON budget_policies (scope);

CREATE TABLE dataset_import_batches (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	batch_uuid VARCHAR(64) NOT NULL, 
	dataset_version VARCHAR(32) NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	checksum_manifest VARCHAR(64), 
	row_counts JSON NOT NULL, 
	error_count INTEGER NOT NULL DEFAULT '0', 
	started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	finished_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (batch_uuid)
);

CREATE TABLE food_safety_info (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(64), 
	topic VARCHAR(100) NOT NULL, 
	risk_type VARCHAR(100) NOT NULL, 
	hazard TEXT NOT NULL, 
	handling TEXT NOT NULL, 
	source VARCHAR(150) NOT NULL, 
	verification ENUM('pending','verified','rejected') NOT NULL DEFAULT 'pending', 
	PRIMARY KEY (id), 
	UNIQUE (code)
);

CREATE TABLE ingredients (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(64), 
	name VARCHAR(100) NOT NULL, 
	category ENUM('Pokok','Protein','Sayur','Buah','Bumbu','Susu','Lainnya') NOT NULL, 
	unit VARCHAR(20) NOT NULL DEFAULT 'kg', 
	description TEXT, 
	image_url VARCHAR(255), 
	is_local BOOL NOT NULL DEFAULT '0', 
	is_in_season BOOL NOT NULL DEFAULT '0', 
	mbg_slot ENUM('pokok','hewani','nabati','sayur','buah','susu'), 
	allergens JSON NOT NULL, 
	`condition` VARCHAR(24), 
	identity_status VARCHAR(24), 
	density_g_per_ml NUMERIC(6, 3), 
	data_status VARCHAR(24), 
	source_data VARCHAR(200), 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'LEGACY', 
	is_active BOOL NOT NULL DEFAULT '0', 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (code)
);

CREATE TABLE nutrition_standards (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(16) NOT NULL, 
	age_group VARCHAR(30) NOT NULL, 
	sex VARCHAR(12) NOT NULL DEFAULT 'Semua', 
	physiology VARCHAR(20) NOT NULL DEFAULT 'Normal', 
	weight_kg NUMERIC(5, 1), 
	height_cm NUMERIC(5, 1), 
	energy_kcal NUMERIC(8, 1) NOT NULL, 
	protein_g NUMERIC(6, 1) NOT NULL, 
	fat_g NUMERIC(6, 1) NOT NULL DEFAULT '0', 
	carb_g NUMERIC(6, 1) NOT NULL DEFAULT '0', 
	fiber_g NUMERIC(6, 1) NOT NULL DEFAULT '0', 
	calcium_mg NUMERIC(8, 1) NOT NULL DEFAULT '0', 
	iron_mg NUMERIC(6, 1) NOT NULL DEFAULT '0', 
	vitamin_a_mcg NUMERIC(8, 1) NOT NULL DEFAULT '0', 
	vitamin_c_mg NUMERIC(6, 1) NOT NULL DEFAULT '0', 
	sodium_mg NUMERIC(8, 1) NOT NULL DEFAULT '0', 
	source VARCHAR(150) NOT NULL DEFAULT 'Permenkes 28/2019', 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_nutrition_standard UNIQUE (age_group, sex, physiology), 
	UNIQUE (code)
);

CREATE INDEX ix_nutrition_standard_lookup ON nutrition_standards (age_group, sex);

CREATE TABLE recipes (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(64), 
	name VARCHAR(100) NOT NULL, 
	category ENUM('Makanan Utama','Sayur','Lauk','Berkuah','Camilan','Minuman') NOT NULL DEFAULT 'Makanan Utama', 
	description TEXT, 
	servings INTEGER NOT NULL DEFAULT '4', 
	cooking_time_min INTEGER NOT NULL DEFAULT '30', 
	image_url VARCHAR(255), 
	image_file_id VARCHAR(120), 
	steps JSON NOT NULL, 
	is_vegetarian BOOL NOT NULL DEFAULT '0', 
	estimated_cost NUMERIC(12, 2) NOT NULL DEFAULT '0', 
	tags JSON NOT NULL, 
	image_key VARCHAR(50), 
	image_alt VARCHAR(255), 
	is_local BOOL NOT NULL DEFAULT '0', 
	in_season BOOL NOT NULL DEFAULT '0', 
	meal_kind VARCHAR(12) NOT NULL DEFAULT 'komponen', 
	net_weight_g NUMERIC(10, 2), 
	cooked_weight_g NUMERIC(10, 2), 
	portion_weight_g NUMERIC(10, 2), 
	cooking_method VARCHAR(100), 
	data_status VARCHAR(24), 
	source_recipe VARCHAR(200), 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'LEGACY', 
	is_active BOOL NOT NULL DEFAULT '0', 
	status_kualitas_resep_final VARCHAR(32), 
	eligibility_resep VARCHAR(32), 
	basis_porsi_status VARCHAR(64), 
	yield_status VARCHAR(80), 
	direct_serving_category VARCHAR(48), 
	source_recipe_final VARCHAR(255), 
	catatan_final TEXT, 
	price_updated_at DATETIME, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (code)
);

CREATE TABLE regions (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	province VARCHAR(100) NOT NULL DEFAULT 'Jawa Timur', 
	PRIMARY KEY (id), 
	UNIQUE (name)
);

CREATE TABLE scraper_runs (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	source VARCHAR(150) NOT NULL, 
	scheduled_at DATETIME, 
	started_at DATETIME, 
	finished_at DATETIME, 
	status ENUM('success','partial','failed') NOT NULL DEFAULT 'failed', 
	items_count INTEGER NOT NULL DEFAULT '0', 
	error_message TEXT, 
	PRIMARY KEY (id)
);

CREATE TABLE system_config (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	config_key VARCHAR(50) NOT NULL, 
	config_value NUMERIC(4, 3) NOT NULL, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (config_key)
);

CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	email VARCHAR(150) NOT NULL, 
	phone VARCHAR(30), 
	password_hash VARCHAR(255) NOT NULL, 
	`role` ENUM('user','petugas_sppg','petugas_lapangan','admin','guest') NOT NULL, 
	is_active BOOL NOT NULL DEFAULT '1', 
	token_version INTEGER NOT NULL DEFAULT '0', 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE UNIQUE INDEX ix_users_google_sub ON users (google_sub);

CREATE INDEX ix_users_role ON users (`role`);

CREATE TABLE allergen_final_evidence (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	component_name VARCHAR(120) NOT NULL, 
	component_status VARCHAR(64) NOT NULL, 
	quality_status VARCHAR(16), 
	status_verifikasi VARCHAR(32), 
	cross_contact_status VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN', 
	not_guaranteed_free VARCHAR(4) NOT NULL DEFAULT 'ya', 
	source VARCHAR(255), 
	catatan TEXT, 
	possible_allergens TEXT, 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'FINAL_5B311', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_allergen_final_component UNIQUE (ingredient_id, component_name, component_status), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE INDEX ix_allergen_final_evidence_ingredient_id ON allergen_final_evidence (ingredient_id);

CREATE TABLE family_members (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER NOT NULL, 
	name VARCHAR(100), 
	age INTEGER NOT NULL, 
	age_group ENUM('balita','anak','dewasa','lansia'), 
	gender ENUM('laki-laki','perempuan'), 
	weight_kg NUMERIC(5, 1) NOT NULL, 
	height_cm NUMERIC(5, 1), 
	activity_level ENUM('rendah','sedang','tinggi') NOT NULL DEFAULT 'sedang', 
	allergies VARCHAR(255), 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_family_members_user_id ON family_members (user_id);

CREATE TABLE favorites (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER NOT NULL, 
	recipe_id INTEGER NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE CASCADE
);

CREATE INDEX ix_favorites_recipe_id ON favorites (recipe_id);

CREATE INDEX ix_favorites_user_id ON favorites (user_id);

CREATE TABLE final_ingredient_attributes (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	nama_bahan_asli VARCHAR(160), 
	kelompok_bahan VARCHAR(32), 
	subkelompok VARCHAR(64), 
	nama_latin_kandidat VARCHAR(120), 
	status_nama_latin_kandidat VARCHAR(24), 
	kondisi_bahan_kandidat VARCHAR(24), 
	status_kondisi_kandidat VARCHAR(64), 
	status_satuan VARCHAR(64), 
	canonical_decision VARCHAR(64), 
	status_gizi VARCHAR(16), 
	status_alergen VARCHAR(24), 
	status_harga VARCHAR(16), 
	status_lokal VARCHAR(64), 
	eligibility_master VARCHAR(32), 
	catatan_kualitas TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_final_ingredient_attributes UNIQUE (ingredient_id), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE TABLE history_entries (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER NOT NULL, 
	kind ENUM('recommendation','meal-plan') NOT NULL, 
	recipe_id INTEGER, 
	note VARCHAR(255), 
	saved_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE SET NULL
);

CREATE INDEX ix_history_entries_user_id ON history_entries (user_id);

CREATE INDEX ix_history_entries_recipe_id ON history_entries (recipe_id);

CREATE TABLE ingredient_allergens (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	token VARCHAR(40) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	cross_contamination_risk VARCHAR(24), 
	source VARCHAR(200), 
	data_status VARCHAR(24), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_ingredient_allergen UNIQUE (ingredient_id, token), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE INDEX ix_ingredient_allergens_ingredient_id ON ingredient_allergens (ingredient_id);

CREATE TABLE ingredient_id_map (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	legacy_code VARCHAR(64) NOT NULL, 
	legacy_ingredient_id INTEGER, 
	canonical_id VARCHAR(16) NOT NULL, 
	final_ingredient_id INTEGER, 
	mapping_method VARCHAR(64) NOT NULL, 
	evidence_source VARCHAR(255), 
	verified_at DATETIME, 
	mapping_status VARCHAR(24) NOT NULL DEFAULT 'verified_exact', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_ingredient_map_legacy_code UNIQUE (legacy_code), 
	CONSTRAINT uq_ingredient_map_canonical_id UNIQUE (canonical_id), 
	FOREIGN KEY(legacy_ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL, 
	FOREIGN KEY(final_ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL
);

CREATE TABLE local_availability (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	region_id INTEGER NOT NULL, 
	level ENUM('abundant','available','limited','not_available','unknown') NOT NULL DEFAULT 'available', 
	source VARCHAR(150), 
	data_status VARCHAR(24), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_local_ingredient_region UNIQUE (ingredient_id, region_id), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE, 
	FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE CASCADE
);

CREATE INDEX ix_local_availability_region_id ON local_availability (region_id);

CREATE INDEX ix_local_availability_ingredient_id ON local_availability (ingredient_id);

CREATE TABLE local_production_records (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER, 
	commodity_name VARCHAR(120) NOT NULL, 
	mapping_status VARCHAR(64) NOT NULL DEFAULT 'unmapped', 
	region_id INTEGER, 
	region_name VARCHAR(120), 
	period_year INTEGER NOT NULL, 
	period_month INTEGER, 
	data_kind VARCHAR(32) NOT NULL, 
	value NUMERIC(14, 3), 
	unit VARCHAR(20), 
	source_institution VARCHAR(150), 
	source_url VARCHAR(255), 
	source_document_id VARCHAR(80), 
	data_status VARCHAR(24) NOT NULL DEFAULT 'unverified', 
	estimation_method VARCHAR(200), 
	dedupe_key VARCHAR(32) NOT NULL, 
	notes TEXT, 
	wilayah_operasional VARCHAR(24), 
	source_observation_id VARCHAR(32), 
	id_bahan_kandidat VARCHAR(160), 
	status_kualitas VARCHAR(16), 
	catatan_final TEXT, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_local_production_dedupe UNIQUE (dedupe_key), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL, 
	FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE SET NULL
);

CREATE INDEX ix_local_production_ingredient ON local_production_records (ingredient_id);

CREATE INDEX ix_local_production_wilayah ON local_production_records (region_id, period_year);

CREATE INDEX ix_local_production_jenis ON local_production_records (data_kind);

CREATE TABLE market_vendors (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	import_key VARCHAR(120), 
	vendor_name VARCHAR(160) NOT NULL, 
	vendor_type VARCHAR(32) NOT NULL DEFAULT 'WARUNG_MAKAN', 
	kabupaten_kota VARCHAR(96), 
	kecamatan VARCHAR(96), 
	desa_kelurahan VARCHAR(96), 
	address VARCHAR(255), 
	location VARCHAR(160), 
	wilayah_operasional VARCHAR(32) NOT NULL DEFAULT 'MADIUN_LOCAL', 
	source_name VARCHAR(160) NOT NULL, 
	source_url VARCHAR(255), 
	source_type VARCHAR(32) NOT NULL, 
	source_date DATE, 
	collected_at DATETIME, 
	verification_status VARCHAR(16) NOT NULL DEFAULT 'UNVERIFIED', 
	vendor_status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE_OBSERVED', 
	is_active BOOL NOT NULL DEFAULT '1', 
	notes TEXT, 
	created_by INTEGER, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_market_vendor_import_key UNIQUE (import_key), 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_market_vendors_wilayah ON market_vendors (kabupaten_kota, vendor_type);

CREATE TABLE notifications (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	code VARCHAR(64), 
	user_id INTEGER, 
	title VARCHAR(150) NOT NULL, 
	message VARCHAR(500) NOT NULL, 
	kind ENUM('info','success','warning') NOT NULL DEFAULT 'info', 
	`read` BOOL NOT NULL DEFAULT '0', 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (code), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_notifications_user_id ON notifications (user_id);

CREATE TABLE nutrition_attribute_status (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	nutrien VARCHAR(32) NOT NULL, 
	nilai NUMERIC(12, 4), 
	sel_kosong BOOL NOT NULL DEFAULT '0', 
	status_kualitas VARCHAR(16), 
	status_padanan VARCHAR(24), 
	status_sumber VARCHAR(64), 
	basis_nilai_gizi VARCHAR(80), 
	karantina_5b33 BOOL NOT NULL DEFAULT '0', 
	eligibility_atribut VARCHAR(32) NOT NULL, 
	alasan TEXT, 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'FINAL_5B311', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_nutrition_attr_ingredient_nutrient UNIQUE (ingredient_id, nutrien), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE INDEX ix_nutrition_attribute_status_ingredient_id ON nutrition_attribute_status (ingredient_id);

CREATE TABLE nutrition_facts (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	calories NUMERIC(8, 1), 
	protein NUMERIC(8, 1), 
	carbs NUMERIC(8, 1), 
	fat NUMERIC(8, 1), 
	fiber NUMERIC(8, 1), 
	bdd_percent NUMERIC(5, 1), 
	calcium_mg NUMERIC(8, 1), 
	iron_mg NUMERIC(8, 1), 
	vitamin_a_mcg NUMERIC(8, 1), 
	vitamin_c_mg NUMERIC(8, 1), 
	sugar_g NUMERIC(8, 1), 
	sodium_mg NUMERIC(8, 1), 
	basis VARCHAR(60), 
	`condition` VARCHAR(24), 
	data_status VARCHAR(24), 
	bdd_status VARCHAR(24), 
	status_kualitas_komposisi VARCHAR(16), 
	eligibility_komposisi VARCHAR(32), 
	karantina_5b33 BOOL NOT NULL DEFAULT '0', 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'LEGACY', 
	estimation_method VARCHAR(200), 
	value_status JSON, 
	details JSON NOT NULL, 
	source VARCHAR(100) NOT NULL DEFAULT 'TKPI Kemenkes RI', 
	PRIMARY KEY (id), 
	UNIQUE (ingredient_id), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE TABLE nutrition_variants (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	variant_key VARCHAR(32) NOT NULL, 
	condition_source VARCHAR(60), 
	basis VARCHAR(60), 
	source_ref VARCHAR(120), 
	source VARCHAR(200), 
	source_url VARCHAR(255), 
	source_priority INTEGER NOT NULL DEFAULT '0', 
	data_status VARCHAR(24) NOT NULL DEFAULT 'unverified', 
	value_status JSON, 
	calories NUMERIC(8, 1), 
	protein NUMERIC(8, 1), 
	carbs NUMERIC(8, 1), 
	fat NUMERIC(8, 1), 
	fiber NUMERIC(8, 1), 
	sugar_g NUMERIC(8, 1), 
	sodium_mg NUMERIC(8, 1), 
	calcium_mg NUMERIC(8, 1), 
	iron_mg NUMERIC(8, 1), 
	vitamin_a_mcg NUMERIC(8, 1), 
	vitamin_c_mg NUMERIC(8, 1), 
	bdd_percent NUMERIC(5, 1), 
	estimation_method VARCHAR(200), 
	notes TEXT, 
	identity_key VARCHAR(32) NOT NULL, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_nutrition_variant UNIQUE (identity_key), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE INDEX ix_nutrition_variant_ingredient ON nutrition_variants (ingredient_id);

CREATE INDEX ix_nutrition_variant_status ON nutrition_variants (data_status);

CREATE TABLE prices (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	region_id INTEGER, 
	price NUMERIC(12, 2) NOT NULL, 
	unit VARCHAR(20) NOT NULL DEFAULT 'kg', 
	package_size NUMERIC(10, 3), 
	package_unit VARCHAR(20), 
	price_basis VARCHAR(16), 
	data_status VARCHAR(24), 
	source_url VARCHAR(255), 
	wilayah_administratif VARCHAR(120), 
	wilayah_operasional VARCHAR(24), 
	basis_harga VARCHAR(16), 
	eligibility_harga VARCHAR(32), 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'LEGACY', 
	source_name VARCHAR(160), 
	source_date DATE, 
	collected_at DATETIME, 
	original_price NUMERIC(14, 4), 
	original_unit VARCHAR(40), 
	normalized_price NUMERIC(14, 4), 
	normalized_unit VARCHAR(40), 
	location VARCHAR(160), 
	verification_status VARCHAR(16), 
	expires_at DATE, 
	normalization_note VARCHAR(255), 
	import_key VARCHAR(120), 
	is_active BOOL NOT NULL DEFAULT '1', 
	recorded_date DATE NOT NULL, 
	source_type ENUM('scraper','manual','lapangan') NOT NULL, 
	source VARCHAR(150) NOT NULL, 
	status ENUM('pending','approved','rejected') NOT NULL DEFAULT 'pending', 
	created_by INTEGER, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE, 
	FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE SET NULL, 
	UNIQUE (import_key), 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_prices_created_by ON prices (created_by);

CREATE INDEX ix_prices_lookup ON prices (ingredient_id, region_id, recorded_date);

CREATE INDEX ix_prices_region_id ON prices (region_id);

CREATE INDEX ix_prices_ingredient_id ON prices (ingredient_id);

CREATE TABLE profiles (
	user_id INTEGER NOT NULL, 
	daily_budget NUMERIC(12, 2) NOT NULL, 
	adults_count INTEGER NOT NULL DEFAULT '0', 
	children_count INTEGER NOT NULL DEFAULT '0', 
	toddlers_count INTEGER NOT NULL DEFAULT '0', 
	elderly_count INTEGER NOT NULL DEFAULT '0', 
	family_count INTEGER GENERATED ALWAYS AS (adults_count + children_count + toddlers_count + elderly_count) STORED NOT NULL, 
	region_id INTEGER, 
	preferences JSON NOT NULL, 
	avoided_ingredients JSON NOT NULL, 
	meals_per_day INTEGER NOT NULL DEFAULT '3', 
	include_susu BOOL NOT NULL DEFAULT '1', 
	notifications_enabled BOOL NOT NULL DEFAULT '1', 
	onboarded BOOL NOT NULL DEFAULT '0', 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE SET NULL
);

CREATE TABLE recipe_food_safety (
	recipe_id INTEGER NOT NULL, 
	food_safety_id INTEGER NOT NULL, 
	PRIMARY KEY (recipe_id, food_safety_id), 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE CASCADE, 
	FOREIGN KEY(food_safety_id) REFERENCES food_safety_info (id) ON DELETE CASCADE
);

CREATE TABLE recipe_id_map (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	final_recipe_id INTEGER NOT NULL, 
	id_hidangan VARCHAR(8) NOT NULL, 
	id_resep VARCHAR(16) NOT NULL, 
	legacy_recipe_code VARCHAR(64), 
	legacy_recipe_id INTEGER, 
	mapping_status VARCHAR(32) NOT NULL DEFAULT 'new_final_dataset', 
	evidence VARCHAR(255), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_recipe_map_id_hidangan UNIQUE (id_hidangan), 
	CONSTRAINT uq_recipe_map_final_recipe_id UNIQUE (final_recipe_id), 
	FOREIGN KEY(final_recipe_id) REFERENCES recipes (id) ON DELETE CASCADE, 
	FOREIGN KEY(legacy_recipe_id) REFERENCES recipes (id) ON DELETE SET NULL
);

CREATE TABLE recipe_ingredients (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	recipe_id INTEGER NOT NULL, 
	ingredient_id INTEGER, 
	name VARCHAR(100) NOT NULL, 
	quantity NUMERIC(10, 3) NOT NULL, 
	unit VARCHAR(20) NOT NULL DEFAULT 'kg', 
	estimated_price NUMERIC(12, 2) NOT NULL DEFAULT '0', 
	is_pantry BOOL NOT NULL DEFAULT '0', 
	note VARCHAR(100), 
	weight_gross_g NUMERIC(10, 2), 
	weight_net_g NUMERIC(10, 2), 
	original_unit VARCHAR(20), 
	cooking_method VARCHAR(100), 
	data_status VARCHAR(24), 
	sumber_metode VARCHAR(255), 
	status_nutrisi_bahan VARCHAR(16), 
	dataset_version VARCHAR(16) NOT NULL DEFAULT 'LEGACY', 
	PRIMARY KEY (id), 
	CONSTRAINT uq_recipe_ingredient UNIQUE (recipe_id, ingredient_id), 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE CASCADE, 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL
);

CREATE INDEX ix_recipe_ingredients_recipe_id ON recipe_ingredients (recipe_id);

CREATE INDEX ix_recipe_ingredients_ingredient_id ON recipe_ingredients (ingredient_id);

CREATE TABLE recipe_nutrition (
	recipe_id INTEGER NOT NULL, 
	calories NUMERIC(8, 1), 
	protein NUMERIC(8, 1), 
	carbohydrates NUMERIC(8, 1), 
	fat NUMERIC(8, 1), 
	fiber NUMERIC(8, 1), 
	PRIMARY KEY (recipe_id), 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE CASCADE
);

CREATE TABLE recommendations (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER, 
	budget NUMERIC(12, 2) NOT NULL, 
	family_count INTEGER NOT NULL, 
	region_id INTEGER, 
	month INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL DEFAULT 'completed', 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE SET NULL
);

CREATE INDEX ix_recommendations_user_id ON recommendations (user_id);

CREATE TABLE refresh_tokens (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER NOT NULL, 
	token_hash VARCHAR(64) NOT NULL, 
	expires_at DATETIME NOT NULL, 
	revoked_at DATETIME, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_refresh_tokens_user_id ON refresh_tokens (user_id);

CREATE UNIQUE INDEX ix_refresh_tokens_token_hash ON refresh_tokens (token_hash);

CREATE TABLE seasonal_availability (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	ingredient_id INTEGER NOT NULL, 
	month INTEGER NOT NULL, 
	status ENUM('in_season','shoulder','off_season','unknown') NOT NULL DEFAULT 'in_season', 
	source VARCHAR(150), 
	data_status VARCHAR(24), 
	PRIMARY KEY (id), 
	CONSTRAINT uq_seasonal_ingredient_month UNIQUE (ingredient_id, month), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE
);

CREATE INDEX ix_seasonal_availability_ingredient_id ON seasonal_availability (ingredient_id);

CREATE TABLE seasonal_evidence (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	evidence_id VARCHAR(32) NOT NULL, 
	ingredient_id INTEGER, 
	nama_bahan VARCHAR(120), 
	wilayah_operasional VARCHAR(24), 
	status_bukti_musiman VARCHAR(40), 
	tingkat_kepastian VARCHAR(40), 
	komoditas_sumber VARCHAR(120), 
	periode VARCHAR(120), 
	jenis_bukti VARCHAR(160), 
	sumber_id VARCHAR(32), 
	source_url VARCHAR(255), 
	bukti TEXT, 
	keterbatasan TEXT, 
	eligibility_musiman VARCHAR(24), 
	catatan_final TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_seasonal_evidence_ingredient_evidence UNIQUE (ingredient_id, evidence_id), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL
);

CREATE INDEX ix_seasonal_evidence_ingredient_id ON seasonal_evidence (ingredient_id);

CREATE TABLE sppg_officers (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER NOT NULL, 
	nip VARCHAR(50) NOT NULL, 
	sppg_unit VARCHAR(150) NOT NULL, 
	region VARCHAR(100) NOT NULL, 
	position VARCHAR(100), 
	assignment_letter_file_id VARCHAR(255), 
	assignment_letter_path VARCHAR(500), 
	assignment_letter_name VARCHAR(255), 
	assignment_letter_uploaded_at DATETIME, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX ix_sppg_officers_nip ON sppg_officers (nip);

CREATE TABLE llm_explanations (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	recommendation_id INTEGER, 
	recipe_id INTEGER, 
	explanation_text TEXT NOT NULL, 
	model VARCHAR(100), 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(recommendation_id) REFERENCES recommendations (id) ON DELETE CASCADE, 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE CASCADE
);

CREATE INDEX ix_llm_explanations_recommendation_id ON llm_explanations (recommendation_id);

CREATE TABLE local_production_history (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	record_id INTEGER, 
	dedupe_key VARCHAR(32) NOT NULL, 
	commodity_name VARCHAR(120), 
	region_name VARCHAR(120), 
	period_year INTEGER, 
	period_month INTEGER, 
	data_kind VARCHAR(32), 
	unit VARCHAR(20), 
	action VARCHAR(16) NOT NULL, 
	old_value NUMERIC(14, 3), 
	new_value NUMERIC(14, 3), 
	old_unit VARCHAR(20), 
	new_unit VARCHAR(20), 
	changed_fields JSON NOT NULL, 
	change_source VARCHAR(40), 
	changed_by INTEGER, 
	changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(record_id) REFERENCES local_production_records (id) ON DELETE SET NULL, 
	FOREIGN KEY(changed_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_local_production_history_key ON local_production_history (dedupe_key);

CREATE INDEX ix_local_production_history_record ON local_production_history (record_id);

CREATE TABLE market_menus (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	import_key VARCHAR(120), 
	vendor_id INTEGER NOT NULL, 
	vendor_menu_name VARCHAR(200) NOT NULL, 
	standardized_menu_name VARCHAR(120), 
	menu_category VARCHAR(32) NOT NULL, 
	menu_form VARCHAR(24) NOT NULL DEFAULT 'UNKNOWN', 
	serving_description VARCHAR(255), 
	portion_weight_g NUMERIC(8, 1), 
	availability_status VARCHAR(24) NOT NULL DEFAULT 'AVAILABLE', 
	source_name VARCHAR(160) NOT NULL, 
	source_url VARCHAR(255), 
	source_type VARCHAR(32) NOT NULL, 
	source_date DATE, 
	collected_at DATETIME, 
	verification_status VARCHAR(16) NOT NULL DEFAULT 'UNVERIFIED', 
	is_active BOOL NOT NULL DEFAULT '1', 
	notes TEXT, 
	created_by INTEGER, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_market_menu_vendor_name UNIQUE (vendor_id, vendor_menu_name), 
	CONSTRAINT uq_market_menu_import_key UNIQUE (import_key), 
	FOREIGN KEY(vendor_id) REFERENCES market_vendors (id) ON DELETE RESTRICT, 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_market_menus_vendor_id ON market_menus (vendor_id);

CREATE INDEX ix_market_menus_kategori ON market_menus (menu_category);

CREATE TABLE price_history (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	price_id INTEGER, 
	ingredient_id INTEGER NOT NULL, 
	region_id INTEGER, 
	price NUMERIC(12, 2) NOT NULL, 
	unit VARCHAR(20) NOT NULL DEFAULT 'kg', 
	recorded_date DATE NOT NULL, 
	source VARCHAR(150) NOT NULL, 
	source_type ENUM('scraper','manual','lapangan') NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	action VARCHAR(30) NOT NULL, 
	changed_by INTEGER, 
	changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(price_id) REFERENCES prices (id) ON DELETE SET NULL, 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE, 
	FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE SET NULL, 
	FOREIGN KEY(changed_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_price_history_price_id ON price_history (price_id);

CREATE INDEX ix_price_history_ingredient_id ON price_history (ingredient_id);

CREATE TABLE price_verifications (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	price_id INTEGER NOT NULL, 
	admin_id INTEGER, 
	status ENUM('approved','rejected') NOT NULL, 
	note VARCHAR(255), 
	verified_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(price_id) REFERENCES prices (id) ON DELETE CASCADE, 
	FOREIGN KEY(admin_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_price_verifications_price_id ON price_verifications (price_id);

CREATE TABLE recommendation_items (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	recommendation_id INTEGER NOT NULL, 
	recipe_id INTEGER NOT NULL, 
	score_nutrition NUMERIC(5, 2) NOT NULL DEFAULT '0', 
	score_budget NUMERIC(5, 2) NOT NULL DEFAULT '0', 
	score_seasonal NUMERIC(5, 2) NOT NULL DEFAULT '0', 
	score_local NUMERIC(5, 2) NOT NULL DEFAULT '0', 
	score_total NUMERIC(5, 2) NOT NULL DEFAULT '0', 
	estimated_cost NUMERIC(12, 2) NOT NULL DEFAULT '0', 
	`rank` INTEGER NOT NULL, 
	is_selected BOOL NOT NULL DEFAULT '0', 
	PRIMARY KEY (id), 
	FOREIGN KEY(recommendation_id) REFERENCES recommendations (id) ON DELETE CASCADE, 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE CASCADE
);

CREATE INDEX ix_recommendation_items_recommendation_id ON recommendation_items (recommendation_id);

CREATE TABLE schools (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	sppg_officer_id INTEGER NOT NULL, 
	name VARCHAR(150) NOT NULL, 
	npsn VARCHAR(20), 
	address VARCHAR(255), 
	region VARCHAR(100) NOT NULL, 
	is_active BOOL NOT NULL, 
	include_saturday BOOL NOT NULL DEFAULT '0',
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(sppg_officer_id) REFERENCES sppg_officers (id) ON DELETE CASCADE
);

CREATE INDEX ix_schools_sppg_officer_id ON schools (sppg_officer_id);

CREATE INDEX ix_schools_npsn ON schools (npsn);

CREATE TABLE scraped_prices (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	tanggal DATE NOT NULL, 
	wilayah VARCHAR(60) NOT NULL, 
	komoditas VARCHAR(160) NOT NULL, 
	satuan VARCHAR(40) NOT NULL, 
	harga NUMERIC(12, 2) NOT NULL, 
	source VARCHAR(150) NOT NULL DEFAULT 'SISKAPERBAPO Jatim', 
	source_url VARCHAR(255), 
	status ENUM('pending','approved','rejected') NOT NULL DEFAULT 'pending', 
	ingredient_id INTEGER, 
	verified_by INTEGER, 
	verified_at DATETIME, 
	verification_note VARCHAR(255), 
	price_id INTEGER, 
	source_name VARCHAR(160), 
	source_type VARCHAR(32), 
	source_date DATE, 
	collected_at DATETIME, 
	original_price NUMERIC(14, 4), 
	original_unit VARCHAR(40), 
	normalized_price NUMERIC(14, 4), 
	normalized_unit VARCHAR(40), 
	location VARCHAR(160), 
	verification_status VARCHAR(16), 
	expires_at DATE, 
	normalization_note VARCHAR(255), 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_scraped_prices_key UNIQUE (tanggal, wilayah, komoditas, satuan), 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL, 
	FOREIGN KEY(verified_by) REFERENCES users (id) ON DELETE SET NULL, 
	FOREIGN KEY(price_id) REFERENCES prices (id) ON DELETE SET NULL
);

CREATE INDEX ix_scraped_prices_wilayah_tanggal ON scraped_prices (wilayah, tanggal);

CREATE INDEX ix_scraped_prices_price_id ON scraped_prices (price_id);

CREATE INDEX ix_scraped_prices_ingredient_id ON scraped_prices (ingredient_id);

CREATE TABLE beneficiary_groups (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	school_id INTEGER NOT NULL, 
	level ENUM('sd_1_3','sd_4_6','smp','sma','lainnya') NOT NULL, 
	label VARCHAR(100), 
	student_count INTEGER NOT NULL, 
	budget_per_portion NUMERIC(12, 2), 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(school_id) REFERENCES schools (id) ON DELETE CASCADE
);

CREATE INDEX ix_beneficiary_groups_school_id ON beneficiary_groups (school_id);

CREATE TABLE market_price_observations (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	import_key VARCHAR(120), 
	market_menu_id INTEGER NOT NULL, 
	observed_price_idr INTEGER NOT NULL, 
	original_price NUMERIC(14, 4) NOT NULL, 
	original_unit VARCHAR(40) NOT NULL DEFAULT 'porsi', 
	normalized_price NUMERIC(14, 4), 
	normalized_unit VARCHAR(40), 
	normalization_note VARCHAR(255), 
	location VARCHAR(160), 
	source_name VARCHAR(160) NOT NULL, 
	source_url VARCHAR(255), 
	source_type VARCHAR(32) NOT NULL, 
	source_date DATE, 
	collected_at DATETIME, 
	verification_status VARCHAR(16) NOT NULL DEFAULT 'UNVERIFIED', 
	expires_at DATE, 
	notes TEXT, 
	recorded_by INTEGER, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_market_observation_import_key UNIQUE (import_key), 
	FOREIGN KEY(market_menu_id) REFERENCES market_menus (id) ON DELETE RESTRICT, 
	FOREIGN KEY(recorded_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_market_price_observations_market_menu_id ON market_price_observations (market_menu_id);

CREATE INDEX ix_market_obs_menu_status ON market_price_observations (market_menu_id, verification_status);

CREATE TABLE market_price_status_history (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	observation_id INTEGER NOT NULL, 
	from_status VARCHAR(16), 
	to_status VARCHAR(16) NOT NULL, 
	reason VARCHAR(255) NOT NULL, 
	changed_by INTEGER, 
	changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(observation_id) REFERENCES market_price_observations (id) ON DELETE CASCADE, 
	FOREIGN KEY(changed_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_market_status_history_obs ON market_price_status_history (observation_id);

CREATE TABLE meal_plans (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER, 
	recipe_id INTEGER, 
	day_of_week ENUM('senin','selasa','rabu','kamis','jumat','sabtu','minggu') NOT NULL, 
	meal_type ENUM('sarapan','selingan-pagi','makan-siang','selingan-sore','makan-malam') NOT NULL, 
	week_id VARCHAR(50), 
	note VARCHAR(255), 
	school_id INTEGER, 
	beneficiary_group_id INTEGER, 
	mbg_slot ENUM('pokok','hewani','nabati','sayur','buah','susu'), 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(recipe_id) REFERENCES recipes (id) ON DELETE SET NULL, 
	FOREIGN KEY(school_id) REFERENCES schools (id) ON DELETE CASCADE, 
	FOREIGN KEY(beneficiary_group_id) REFERENCES beneficiary_groups (id) ON DELETE CASCADE
);

CREATE INDEX ix_meal_plans_user_id ON meal_plans (user_id);

CREATE INDEX ix_meal_plans_beneficiary_group_id ON meal_plans (beneficiary_group_id);

CREATE INDEX ix_meal_plans_school_id ON meal_plans (school_id);

CREATE TABLE shopping_lists (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	user_id INTEGER, 
	meal_plan_id INTEGER, 
	title VARCHAR(150) NOT NULL DEFAULT 'Belanja hari ini', 
	total_estimate NUMERIC(12, 2) NOT NULL DEFAULT '0', 
	notes TEXT, 
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(meal_plan_id) REFERENCES meal_plans (id) ON DELETE SET NULL
);

CREATE INDEX ix_shopping_lists_user_id ON shopping_lists (user_id);

CREATE TABLE shopping_list_items (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	list_id INTEGER NOT NULL, 
	ingredient_id INTEGER, 
	name VARCHAR(100) NOT NULL, 
	quantity NUMERIC(10, 3) NOT NULL DEFAULT '1', 
	unit VARCHAR(20) NOT NULL DEFAULT 'kg', 
	estimated_price NUMERIC(12, 2) NOT NULL DEFAULT '0', 
	checked BOOL NOT NULL DEFAULT '0', 
	PRIMARY KEY (id), 
	FOREIGN KEY(list_id) REFERENCES shopping_lists (id) ON DELETE CASCADE, 
	FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE SET NULL
);

CREATE INDEX ix_shopping_list_items_list_id ON shopping_list_items (list_id);
