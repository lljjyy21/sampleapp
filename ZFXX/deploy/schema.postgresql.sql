-- Reference schema. Service initialization also creates configuration rows.
CREATE TABLE attempt_buckets (
	id VARCHAR(64) NOT NULL, 
	count INTEGER NOT NULL, 
	until INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE audit_events (
	id VARCHAR(64) NOT NULL, 
	actor TEXT NOT NULL, 
	action TEXT NOT NULL, 
	subject TEXT NOT NULL, 
	detail TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE legal_versions (
	version VARCHAR(100) NOT NULL, 
	digest TEXT NOT NULL, 
	body TEXT NOT NULL, 
	privacy TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	PRIMARY KEY (version)
);

CREATE TABLE members (
	id VARCHAR(64) NOT NULL, 
	phone VARCHAR(32) NOT NULL, 
	name TEXT NOT NULL, 
	role TEXT NOT NULL, 
	permissions TEXT NOT NULL, 
	active BOOLEAN NOT NULL, 
	qualified BOOLEAN NOT NULL, 
	points INTEGER NOT NULL, 
	agreement_version TEXT NOT NULL, 
	agreement_hash TEXT NOT NULL, 
	cycle_start INTEGER NOT NULL, 
	cycle_end INTEGER NOT NULL, 
	renewal_ready BOOLEAN NOT NULL, 
	representative BOOLEAN NOT NULL, 
	organization TEXT NOT NULL, 
	mfa BYTEA NOT NULL, 
	totp_step INTEGER NOT NULL, 
	openid VARCHAR(128), 
	PRIMARY KEY (id), 
	CHECK (points >= 0), 
	UNIQUE (phone), 
	UNIQUE (openid)
);

CREATE TABLE model_config (
	id VARCHAR(64) NOT NULL, 
	provider TEXT NOT NULL, 
	base TEXT NOT NULL, 
	name TEXT NOT NULL, 
	secret BYTEA NOT NULL, 
	version INTEGER NOT NULL, 
	updated INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE phone_login_decoys (
	id VARCHAR(64) NOT NULL, 
	phone_hash VARCHAR(64) NOT NULL, 
	expires INTEGER NOT NULL, 
	attempts INTEGER NOT NULL, 
	channel TEXT NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (phone_hash)
);

CREATE TABLE wechat_code_replays (
	id VARCHAR(64) NOT NULL, 
	expires INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE answers (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	request_id VARCHAR(120) NOT NULL, 
	question_hash TEXT NOT NULL, 
	answer TEXT NOT NULL, 
	sources TEXT NOT NULL, 
	charged INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (member_id, request_id), 
	FOREIGN KEY(member_id) REFERENCES members (id)
);

CREATE TABLE assets (
	id VARCHAR(64) NOT NULL, 
	owner VARCHAR(64) NOT NULL, 
	title TEXT NOT NULL, 
	summary TEXT NOT NULL, 
	kind TEXT NOT NULL, 
	content TEXT NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	created INTEGER NOT NULL, 
	status TEXT NOT NULL, 
	source TEXT NOT NULL, 
	rights_holder TEXT NOT NULL, 
	contact TEXT NOT NULL, 
	audience TEXT NOT NULL, 
	expires INTEGER NOT NULL, 
	enterprise BOOLEAN NOT NULL, 
	organization TEXT NOT NULL, 
	representative VARCHAR(64), 
	rep_confirmed INTEGER NOT NULL, 
	review_notes TEXT NOT NULL, 
	auth_version TEXT NOT NULL, 
	revision INTEGER NOT NULL, 
	filename TEXT NOT NULL, 
	original BYTEA NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(owner) REFERENCES members (id), 
	FOREIGN KEY(representative) REFERENCES members (id)
);

CREATE TABLE auth_sessions (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	expires INTEGER NOT NULL, 
	mfa BOOLEAN NOT NULL, 
	agreement_hash TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(member_id) REFERENCES members (id)
);

CREATE TABLE legal_document_digests (
	version VARCHAR(100) NOT NULL, 
	body_hash TEXT NOT NULL, 
	privacy_hash TEXT NOT NULL, 
	PRIMARY KEY (version), 
	FOREIGN KEY(version) REFERENCES legal_versions (version)
);

CREATE TABLE login_otps (
	member_id VARCHAR(64) NOT NULL, 
	digest TEXT NOT NULL, 
	expires INTEGER NOT NULL, 
	attempts INTEGER NOT NULL, 
	UNIQUE (member_id), 
	FOREIGN KEY(member_id) REFERENCES members (id)
);

CREATE TABLE manual_grants (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	amount INTEGER NOT NULL, 
	reason TEXT NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	approver VARCHAR(64), 
	created INTEGER NOT NULL, 
	status TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	FOREIGN KEY(creator) REFERENCES members (id), 
	FOREIGN KEY(approver) REFERENCES members (id)
);

CREATE TABLE member_consents (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	version TEXT NOT NULL, 
	digest TEXT NOT NULL, 
	method TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	auth_ref TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(member_id) REFERENCES members (id)
);

CREATE TABLE model_tests (
	id VARCHAR(64) NOT NULL, 
	creator VARCHAR(64) NOT NULL, 
	provider TEXT NOT NULL, 
	base TEXT NOT NULL, 
	name TEXT NOT NULL, 
	secret BYTEA NOT NULL, 
	version INTEGER NOT NULL, 
	expires INTEGER NOT NULL, 
	change_type TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(creator) REFERENCES members (id)
);

CREATE TABLE point_entries (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	delta INTEGER NOT NULL, 
	reason TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	reference VARCHAR(200) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	UNIQUE (reference)
);

CREATE TABLE wechat_member_bindings (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	appid VARCHAR(128) NOT NULL, 
	identity_hash VARCHAR(64) NOT NULL, 
	created INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (member_id), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	UNIQUE (identity_hash)
);

CREATE TABLE asset_attachment_parts (
	asset_id VARCHAR(64) NOT NULL, 
	description_length INTEGER NOT NULL, 
	UNIQUE (asset_id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE asset_grants (
	asset_id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	UNIQUE (asset_id, member_id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(member_id) REFERENCES members (id)
);

CREATE TABLE asset_ratings (
	asset_id VARCHAR(64) NOT NULL, 
	product TEXT NOT NULL, 
	version TEXT NOT NULL, 
	scenario TEXT NOT NULL, 
	period VARCHAR(7) NOT NULL, 
	score INTEGER NOT NULL, 
	would_choose BOOLEAN NOT NULL, 
	organization_key TEXT NOT NULL, 
	group_key VARCHAR(64) NOT NULL, 
	duplicate_key VARCHAR(64) NOT NULL, 
	PRIMARY KEY (asset_id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE asset_review_returns (
	asset_id VARCHAR(64) NOT NULL, 
	revision INTEGER NOT NULL, 
	reason TEXT NOT NULL, 
	reviewer VARCHAR(64) NOT NULL, 
	created INTEGER NOT NULL, 
	UNIQUE (asset_id, revision), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(reviewer) REFERENCES members (id)
);

CREATE TABLE content_rewards (
	fingerprint VARCHAR(64) NOT NULL, 
	asset_id VARCHAR(64) NOT NULL, 
	PRIMARY KEY (fingerprint), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE enterprise_designations (
	asset_id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	UNIQUE (asset_id, member_id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id), 
	FOREIGN KEY(member_id) REFERENCES members (id)
);

CREATE TABLE manual_grant_requests (
	id VARCHAR(64) NOT NULL, 
	grant_id VARCHAR(64) NOT NULL, 
	payload_hash TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(grant_id) REFERENCES manual_grants (id)
);

CREATE TABLE member_asset_feedback (
	member_id VARCHAR(64) NOT NULL, 
	asset_id VARCHAR(64) NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	organization_key TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	UNIQUE (member_id, asset_id, kind), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE member_favorites (
	member_id VARCHAR(64) NOT NULL, 
	asset_id VARCHAR(64) NOT NULL, 
	created INTEGER NOT NULL, 
	UNIQUE (member_id, asset_id), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE phone_login_challenges (
	id VARCHAR(64) NOT NULL, 
	member_id VARCHAR(64) NOT NULL, 
	phone_hash TEXT NOT NULL, 
	agreement_version TEXT NOT NULL, 
	agreement_hash TEXT NOT NULL, 
	channel TEXT NOT NULL, 
	sent BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (member_id), 
	FOREIGN KEY(member_id) REFERENCES login_otps (member_id) ON DELETE CASCADE
);

CREATE TABLE phone_session_proofs (
	session_id VARCHAR(64) NOT NULL, 
	phone_hash TEXT NOT NULL, 
	PRIMARY KEY (session_id), 
	FOREIGN KEY(session_id) REFERENCES auth_sessions (id) ON DELETE CASCADE
);

CREATE TABLE published_rating_keys (
	duplicate_key VARCHAR(64) NOT NULL, 
	asset_id VARCHAR(64) NOT NULL, 
	PRIMARY KEY (duplicate_key), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE session_devices (
	id VARCHAR(64) NOT NULL, 
	session_id VARCHAR(64) NOT NULL, 
	label TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (session_id), 
	FOREIGN KEY(session_id) REFERENCES auth_sessions (id) ON DELETE CASCADE
);

CREATE TABLE version_unlocks (
	member_id VARCHAR(64) NOT NULL, 
	asset_id VARCHAR(64) NOT NULL, 
	revision INTEGER NOT NULL, 
	UNIQUE (member_id, asset_id, revision), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	FOREIGN KEY(asset_id) REFERENCES assets (id)
);

CREATE TABLE wechat_device_requests (
	id VARCHAR(64) NOT NULL, 
	display_hash VARCHAR(64) NOT NULL, 
	proof_hash TEXT NOT NULL, 
	channel TEXT NOT NULL, 
	label TEXT NOT NULL, 
	agreement_version TEXT NOT NULL, 
	agreement_hash TEXT NOT NULL, 
	appid TEXT NOT NULL, 
	created INTEGER NOT NULL, 
	expires INTEGER NOT NULL, 
	status TEXT NOT NULL, 
	member_id VARCHAR(64), 
	binding_id VARCHAR(64), 
	source_session VARCHAR(64), 
	mfa BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (display_hash), 
	FOREIGN KEY(member_id) REFERENCES members (id), 
	FOREIGN KEY(binding_id) REFERENCES wechat_member_bindings (id)
);

CREATE TABLE wechat_session_proofs (
	session_id VARCHAR(64) NOT NULL, 
	binding_id VARCHAR(64) NOT NULL, 
	anchor_hash TEXT NOT NULL, 
	channel TEXT NOT NULL, 
	PRIMARY KEY (session_id), 
	FOREIGN KEY(session_id) REFERENCES auth_sessions (id) ON DELETE CASCADE, 
	FOREIGN KEY(binding_id) REFERENCES wechat_member_bindings (id)
);

CREATE TABLE wechat_device_inspections (
	request_id VARCHAR(64) NOT NULL, 
	session_id VARCHAR(64) NOT NULL, 
	UNIQUE (request_id, session_id), 
	FOREIGN KEY(request_id) REFERENCES wechat_device_requests (id) ON DELETE CASCADE, 
	FOREIGN KEY(session_id) REFERENCES auth_sessions (id) ON DELETE CASCADE
);

CREATE INDEX ix_asset_ratings_group_key ON asset_ratings (group_key);
