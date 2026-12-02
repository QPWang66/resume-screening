-- A database as the pre-migration app left it: tables made by create_all, topped up column by
-- column, never stamped by Alembic. The two newest candidate columns (scored_criteria_version,
-- duplicate_of) are missing, so the upgrade has to add them without touching the rows.

CREATE TABLE screening_sessions (
	title VARCHAR,
	job_description VARCHAR NOT NULL,
	keep_count INTEGER NOT NULL,
	hr_notes VARCHAR,
	criteria_human_readable VARCHAR,
	criteria_json VARCHAR,
	criteria_version INTEGER NOT NULL,
	total_resumes INTEGER NOT NULL,
	processed_count INTEGER NOT NULL,
	qualified_count INTEGER NOT NULL,
	total_input_tokens INTEGER NOT NULL,
	total_output_tokens INTEGER NOT NULL,
	total_cache_creation_tokens INTEGER NOT NULL,
	total_cache_read_tokens INTEGER NOT NULL,
	status VARCHAR NOT NULL,
	insights_json VARCHAR,
	blind_mode BOOLEAN NOT NULL,
	id VARCHAR NOT NULL,
	created_at DATETIME NOT NULL,
	criteria_locked_at DATETIME,
	PRIMARY KEY (id)
);

CREATE TABLE candidates (
	filename VARCHAR NOT NULL,
	original_text VARCHAR,
	extraction_warning VARCHAR,
	passed_dealbreakers BOOLEAN,
	rejection_reason VARCHAR,
	final_score INTEGER,
	one_liner VARCHAR,
	category_scores_json VARCHAR,
	strengths_json VARCHAR,
	concerns_json VARCHAR,
	highlights_json VARCHAR,
	interview_questions_json VARCHAR,
	decision VARCHAR,
	notes VARCHAR,
	id VARCHAR NOT NULL,
	session_id VARCHAR NOT NULL,
	parsed_at DATETIME,
	processed_at DATETIME,
	scored_model VARCHAR,
	stored_filename VARCHAR,
	text_hash VARCHAR,
	imported_from_session VARCHAR,
	PRIMARY KEY (id),
	FOREIGN KEY(session_id) REFERENCES screening_sessions (id)
);

CREATE TABLE criteria_conversations (
	id INTEGER NOT NULL,
	session_id VARCHAR NOT NULL,
	role VARCHAR NOT NULL,
	message VARCHAR NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(session_id) REFERENCES screening_sessions (id)
);

INSERT INTO screening_sessions (
	title, job_description, keep_count, criteria_human_readable, criteria_json, criteria_version,
	total_resumes, processed_count, qualified_count, total_input_tokens, total_output_tokens,
	total_cache_creation_tokens, total_cache_read_tokens, status, insights_json, blind_mode, id, created_at
) VALUES
	('Data Analyst', 'We need SQL.', 5, 'Must know SQL', '{"must_have": ["sql"]}', 2,
	 2, 2, 1, 1200, 300, 0, 0, 'completed', '{"summary": "Strong pool"}', 0, 'legacy-done', '2026-02-13 23:06:49.500991'),
	(NULL, 'Backend engineer', 3, NULL, '{}', 1,
	 0, 0, 0, 0, 0, 0, 0, 'processing', NULL, 0, 'legacy-stuck', '2026-02-14 19:29:11.412291');

INSERT INTO candidates (
	filename, original_text, passed_dealbreakers, final_score, one_liner, category_scores_json,
	strengths_json, concerns_json, highlights_json, decision, id, session_id, parsed_at, processed_at, scored_model
) VALUES
	('jane.pdf', 'Jane Doe. Ten years of SQL.', 1, 85, 'Strong SQL', '{"skills": {"score": 90, "evidence": "Ten years of SQL"}}',
	 '["SQL"]', '["No cloud"]', '["Led migrations"]', 'shortlist', 'cand-jane', 'legacy-done',
	 '2026-02-13 23:10:00', '2026-02-13 23:12:00', 'anthropic:claude-sonnet'),
	('joe.pdf', 'Joe Bloggs. Excel only.', 0, 30, 'No SQL', '{"skills": {"score": 20, "evidence": "Excel only"}}',
	 '[]', '["No SQL"]', '[]', NULL, 'cand-joe', 'legacy-done',
	 '2026-02-13 23:10:01', '2026-02-13 23:12:01', 'anthropic:claude-sonnet');

INSERT INTO criteria_conversations (id, session_id, role, message, created_at) VALUES
	(1, 'legacy-done', 'user', 'Add SQL as a must-have', '2026-02-13 23:08:00');
