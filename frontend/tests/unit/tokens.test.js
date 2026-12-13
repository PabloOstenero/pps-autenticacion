import { beforeEach, describe, expect, it } from "vitest";
import { guardarTokens, limpiarTokens, obtenerAccess, obtenerRefresh } from "../../src/tokens";

describe("tokens", () => {
  beforeEach(() => localStorage.clear());

  it("guarda y lee el par de tokens", () => {
    guardarTokens("acc", "ref");
    expect(obtenerAccess()).toBe("acc");
    expect(obtenerRefresh()).toBe("ref");
  });

  it("no sobrescribe un token con un valor vacío", () => {
    guardarTokens("acc", "ref");
    guardarTokens("acc2", undefined);
    expect(obtenerAccess()).toBe("acc2");
    expect(obtenerRefresh()).toBe("ref");
  });

  it("limpia ambos tokens al cerrar sesión", () => {
    guardarTokens("acc", "ref");
    limpiarTokens();
    expect(obtenerAccess()).toBeNull();
    expect(obtenerRefresh()).toBeNull();
  });
});
