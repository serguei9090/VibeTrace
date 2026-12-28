import { describe, expect, test } from "bun:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { useDocumentTitle } from "../index";

describe("useDocumentTitle (WCAG 2.2 SC 2.4.2)", () => {
  test("exports useDocumentTitle from the shared UI barrel and is SSR-safe", () => {
    function SamplePage({ title }: { title: string }) {
      useDocumentTitle(title);
      return React.createElement("main", null, title);
    }

    const html = renderToStaticMarkup(
      React.createElement(SamplePage, { title: "VibeTrace: Quality Gate Dashboard" })
    );
    expect(html).toContain("VibeTrace: Quality Gate Dashboard");
  });
});
