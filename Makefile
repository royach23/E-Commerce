.PHONY: test

test:
	docker compose run --rm server-test pytest -v -p no:cacheprovider $(TEST)
