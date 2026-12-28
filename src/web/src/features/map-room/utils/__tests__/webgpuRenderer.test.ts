import { describe, expect, test } from "bun:test";
import { type GPUEdgeData, type GPUNodeData, WebGPURenderer } from "../webgpuRenderer";

function createMockCanvas2D() {
  const strokeStyles: string[] = [];
  const fillStyles: string[] = [];
  const lineWidths: number[] = [];

  const ctx2d = {
    save() {},
    restore() {},
    clearRect() {},
    scale() {},
    translate() {},
    beginPath() {},
    moveTo() {},
    lineTo() {},
    arc() {},
    stroke() {
      strokeStyles.push(this.strokeStyle);
      lineWidths.push(this.lineWidth);
    },
    fill() {
      fillStyles.push(this.fillStyle);
    },
    fillText() {},
    strokeStyle: "",
    fillStyle: "",
    lineWidth: 1,
    shadowColor: "",
    shadowBlur: 0,
    font: "",
    textAlign: "center",
  };

  const canvas = {
    width: 800,
    height: 600,
    getContext(type: string) {
      if (type === "2d") return ctx2d;
      return null;
    },
  } as unknown as HTMLCanvasElement;

  return { canvas, strokeStyles, fillStyles, lineWidths };
}

const traceNodes: GPUNodeData[] = [
  {
    id: "n1",
    x: 10,
    y: 20,
    radius: 12,
    kind: "function",
    color: [0.937, 0.266, 0.266, 1.0],
    isTrace: true,
    label: "App",
  },
];

const traceEdges: GPUEdgeData[] = [
  {
    id: "n1->n2",
    x1: 10,
    y1: 20,
    x2: 100,
    y2: 200,
    relationType: "calls",
    color: [0.937, 0.266, 0.266, 1.0],
    isTrace: true,
  },
];

describe("WebGPURenderer reduceMotion (WCAG 2.2 SC 2.2.2)", () => {
  test("draws a steady high-contrast static trace highlight when reduceMotion is true", async () => {
    const { canvas, strokeStyles, fillStyles } = createMockCanvas2D();
    const renderer = new WebGPURenderer(canvas);
    const backend = await renderer.initialize();
    expect(backend).toBe("canvas2d");

    renderer.render(traceNodes, traceEdges, { x: 0, y: 0, zoom: 1 }, 0, true);
    renderer.render(traceNodes, traceEdges, { x: 0, y: 0, zoom: 1 }, 1250, true);

    // Edge strokes for trace edges should both be solid rgba(239, 68, 68, 1)
    expect(strokeStyles[0]).toBe("rgba(239, 68, 68, 1)");
    expect(strokeStyles[2]).toBe("rgba(239, 68, 68, 1)");
    // Node fills for trace nodes should both be solid rgba(239, 68, 68, 1)
    expect(fillStyles[0]).toBe("rgba(239, 68, 68, 1)");
    expect(fillStyles[1]).toBe("rgba(239, 68, 68, 1)");

    renderer.dispose();
  });

  test("pulses trace opacity over time when reduceMotion is false", async () => {
    const { canvas, strokeStyles, fillStyles } = createMockCanvas2D();
    const renderer = new WebGPURenderer(canvas);
    await renderer.initialize();

    renderer.render(traceNodes, traceEdges, { x: 0, y: 0, zoom: 1 }, 0, false);
    renderer.render(traceNodes, traceEdges, { x: 0, y: 0, zoom: 1 }, 200, false);

    expect(strokeStyles[0]).not.toBe(strokeStyles[2]);
    expect(fillStyles[0]).not.toBe(fillStyles[1]);

    renderer.dispose();
  });
});
