BEGIN TRANSACTION;
CREATE TABLE article (
	id INTEGER NOT NULL, 
	source_id INTEGER NOT NULL, 
	seen_key BLOB NOT NULL, 
	guid VARCHAR, 
	url VARCHAR NOT NULL, 
	comments_url VARCHAR, 
	title VARCHAR NOT NULL, 
	rss_text VARCHAR NOT NULL, 
	full_text VARCHAR, 
	published_at DATETIME NOT NULL, 
	date_estimated BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	importance INTEGER, 
	status VARCHAR NOT NULL, 
	starred BOOLEAN NOT NULL, 
	starred_at DATETIME, 
	unsummarized BOOLEAN NOT NULL, 
	restored BOOLEAN NOT NULL, 
	preview_only BOOLEAN NOT NULL, 
	summary_error VARCHAR, 
	embedding BLOB, 
	embedding_model VARCHAR, 
	cluster_id INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (source_id, seen_key), 
	FOREIGN KEY(source_id) REFERENCES source (id)
);
INSERT INTO "article" VALUES(1,1,X'61616161616161616161616161616161',NULL,'https://o.test/1',NULL,'Chrome fix','text','full','2026-12-25 08:00:00.000000',0,'2026-12-25 08:00:00.000000',5,'read',1,'2026-12-25 08:00:00.000000',0,0,0,NULL,NULL,NULL,NULL);
INSERT INTO "article" VALUES(2,1,X'62626262626262626262626262626262',NULL,'https://o.test/2',NULL,'Chrome hidden','text','full','2026-12-25 08:00:00.000000',0,'2026-12-25 08:00:00.000000',NULL,'hidden',0,NULL,0,0,0,NULL,NULL,NULL,NULL);
CREATE TABLE articletopic (
	article_id INTEGER NOT NULL, 
	topic_id INTEGER NOT NULL, 
	match_type VARCHAR NOT NULL, 
	match_value VARCHAR NOT NULL, 
	score FLOAT, 
	PRIMARY KEY (article_id, topic_id), 
	FOREIGN KEY(article_id) REFERENCES article (id), 
	FOREIGN KEY(topic_id) REFERENCES topic (id)
);
INSERT INTO "articletopic" VALUES(1,1,'keyword','Chrome',NULL);
CREATE TABLE seenitem (
	source_id INTEGER NOT NULL, 
	"key" BLOB NOT NULL, 
	first_seen DATETIME NOT NULL, 
	last_seen DATETIME NOT NULL, 
	rejected_title VARCHAR, 
	rejected_url VARCHAR, 
	rejected_date DATETIME, 
	reject_reason VARCHAR, 
	PRIMARY KEY (source_id, "key"), 
	FOREIGN KEY(source_id) REFERENCES source (id)
);
INSERT INTO "seenitem" VALUES(1,X'61616161616161616161616161616161','2026-12-25 08:00:00.000000','2026-12-25 08:00:00.000000',NULL,NULL,NULL,NULL);
INSERT INTO "seenitem" VALUES(1,X'62626262626262626262626262626262','2026-12-25 08:00:00.000000','2026-12-25 08:00:00.000000',NULL,NULL,NULL,NULL);
INSERT INTO "seenitem" VALUES(1,X'63636363636363636363636363636363','2026-12-25 08:00:00.000000','2026-12-25 08:00:00.000000','Weather report','https://o.test/3','2026-12-25 08:00:00.000000','no_topic');
CREATE TABLE setting (
	"key" VARCHAR NOT NULL, 
	value VARCHAR NOT NULL, 
	PRIMARY KEY ("key")
);
INSERT INTO "setting" VALUES('onboarded','true');
INSERT INTO "setting" VALUES('provider','"ollama"');
INSERT INTO "setting" VALUES('model','"qwen2.5:3b"');
CREATE TABLE source (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	feed_url VARCHAR NOT NULL, 
	site_url VARCHAR NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	added_at DATETIME NOT NULL, 
	last_attempt DATETIME, 
	last_success DATETIME, 
	etag VARCHAR, 
	last_modified VARCHAR, 
	error_count INTEGER NOT NULL, 
	last_error VARCHAR, 
	failing_since DATETIME, 
	icon BLOB, 
	icon_type VARCHAR, 
	icon_checked DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (feed_url)
);
INSERT INTO "source" VALUES(1,'Old','https://o.test/feed','https://o.test',1,'2026-12-25 08:00:00.000000',NULL,'2026-12-25 08:00:00.000000','"v1"',NULL,0,NULL,NULL,NULL,NULL,NULL);
CREATE TABLE summary (
	id INTEGER NOT NULL, 
	article_id INTEGER NOT NULL, 
	kind VARCHAR NOT NULL, 
	lang VARCHAR NOT NULL, 
	title VARCHAR NOT NULL, 
	text VARCHAR NOT NULL, 
	sentences JSON NOT NULL, 
	model VARCHAR NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (article_id, kind, lang), 
	FOREIGN KEY(article_id) REFERENCES article (id)
);
INSERT INTO "summary" VALUES(1,1,'short','en','T','x','[]','m','2026-12-25 08:00:00.000000');
CREATE TABLE topic (
	id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	keywords JSON NOT NULL, 
	excluded JSON NOT NULL, 
	color INTEGER NOT NULL, 
	description VARCHAR NOT NULL, 
	examples JSON NOT NULL, 
	embedding BLOB, 
	embedding_model VARCHAR, 
	threshold FLOAT, 
	PRIMARY KEY (id)
);
INSERT INTO "topic" VALUES(1,'Browsers','["Chrome"]','[]',0,'','[]',NULL,NULL,NULL);
CREATE INDEX ix_seenitem_first_seen ON seenitem (first_seen);
CREATE INDEX ix_article_source_id ON article (source_id);
CREATE INDEX ix_article_published_at ON article (published_at);
CREATE INDEX ix_articletopic_topic_id ON articletopic (topic_id);
CREATE INDEX ix_summary_article_id ON summary (article_id);
COMMIT;
PRAGMA user_version=2;
