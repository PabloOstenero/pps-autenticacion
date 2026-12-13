import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { aviso, avisos } from "../../src/avisos";

describe("avisos (toasts)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    avisos.splice(0);
  });
  afterEach(() => vi.useRealTimers());

  it("añade un aviso con tipo por defecto y lo retira a los 4 s", () => {
    aviso("Hola");
    expect(avisos).toHaveLength(1);
    expect(avisos[0]).toMatchObject({ mensaje: "Hola", tipo: "info" });
    vi.advanceTimersByTime(3999);
    expect(avisos).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(avisos).toHaveLength(0);
  });

  it("cada aviso se retira por separado", () => {
    aviso("uno", "error");
    vi.advanceTimersByTime(2000);
    aviso("dos", "exito");
    vi.advanceTimersByTime(2000);
    expect(avisos.map((a) => a.mensaje)).toEqual(["dos"]);
  });

  it("no falla si el aviso ya se había retirado", () => {
    aviso("tres");
    avisos.splice(0);
    expect(() => vi.advanceTimersByTime(4000)).not.toThrow();
  });
});
