import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(
  new URL("../src/review/review-validation.ts", import.meta.url),
  "utf8",
);
const { outputText } = ts.transpileModule(source, {
  compilerOptions: {
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ES2022,
  },
});
const { validateReviewFields } = await import(
  `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`
);
const catalog = JSON.parse(
  readFileSync(
    new URL("../src/review/admin-fields.es.json", import.meta.url),
    "utf8",
  ),
);
const copy = JSON.parse(
  readFileSync(
    new URL("../src/review/admin-copy.es.json", import.meta.url),
    "utf8",
  ),
).validation;
for (const name of ["mqtt-port", "f-mport"]) {
  test(`${name}: acepta los extremos y rechaza vacíos, fracciones y valores fuera de rango`, () => {
    const check = (value) =>
      validateReviewFields({ [name]: value }, catalog.fields, [name], copy);
    for (const value of ["1", "65535"]) assert.deepEqual(check(value), {});
    for (const value of ["", "-1", "0", "65536", "1.5", "NaN", "Infinity"])
      assert.ok(check(value)[name], value);
  });
}
test("conversión decimal: conserva cero, fracciones y signo cuando step es any", () => {
  for (const value of ["0", "0.001", "-0.3"])
    assert.deepEqual(
      validateReviewFields(
        { "operation-offset": value },
        catalog.fields,
        ["operation-offset"],
        copy,
      ),
      {},
    );
});
test("solo se validan los campos del recorrido solicitado", () => {
  assert.deepEqual(
    validateReviewFields(
      { "mqtt-port": "-1" },
      catalog.fields,
      ["mqtt-host"],
      copy,
    ),
    {},
  );
});
test("el error no altera el borrador y usa los límites de la definición", () => {
  const values = { "mqtt-port": "-1" };
  const errors = validateReviewFields(
    values,
    catalog.fields,
    ["mqtt-port"],
    copy,
  );
  assert.deepEqual(values, { "mqtt-port": "-1" });
  assert.match(errors["mqtt-port"], /1 y 65535/);
});
