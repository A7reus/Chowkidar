import { describe, expect, it } from "vitest";

import bn from "../../../messages/bn.json";
import en from "../../../messages/en.json";
import { SUPPLIER_ACCEPT } from "./import-suppliers-dialog";
import { DOCUMENT_ACCEPT } from "./upload-document-dialog";

describe("bulk import UI", () => {
  it("has every imports string in both English and Bengali", () => {
    expect(Object.keys(bn.imports).sort()).toEqual(Object.keys(en.imports).sort());
    for (const value of Object.values(bn.imports)) {
      expect(value.trim().length).toBeGreaterThan(0);
    }
  });

  it("only offers the file types the API accepts", () => {
    expect(DOCUMENT_ACCEPT.split(",")).toEqual([".pdf", ".txt", ".md", ".markdown", ".html", ".htm"]);
    expect(SUPPLIER_ACCEPT.split(",")).toEqual([".csv", ".xlsx"]);
  });
});
