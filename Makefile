.PHONY: package test clean

package:
	rm -rf build && mkdir -p build/pkg
	pip install --quiet -r rotation_lambda/requirements.txt -t build/pkg
	cp rotation_lambda/handler.py build/pkg/
	cd build/pkg && python -m zipfile -c ../rotation.zip .

test:
	pytest -q

clean:
	rm -rf build
