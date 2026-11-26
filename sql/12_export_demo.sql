SELECT jsonb_object_agg(fixture_key, payload)
FROM albatross_demo.fixture_document;
