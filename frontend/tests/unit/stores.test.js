import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../src/api", () => ({ solicitar: vi.fn() }));

import { solicitar } from "../../src/api";
import { useAuthStore } from "../../src/stores/auth";
import { useCarritoStore } from "../../src/stores/carrito";
import { guardarTokens, obtenerAccess, obtenerRefresh } from "../../src/tokens";

const USUARIO = { username: "ana", rol: "staff", creado: "2026-01-01T00:00:00Z" };

beforeEach(() => {
  setActivePinia(createPinia());
  localStorage.clear();
  solicitar.mockReset();
});

describe("store de autenticación", () => {
  it("getters según el rol", () => {
    const auth = useAuthStore();
    expect([auth.autenticado, auth.rol, auth.esGestor, auth.esDueno]).toEqual([false, null, false, false]);

    auth.usuario = { ...USUARIO, rol: "client" };
    expect([auth.autenticado, auth.esGestor, auth.esDueno]).toEqual([true, false, false]);
    auth.usuario = { ...USUARIO, rol: "staff" };
    expect([auth.esGestor, auth.esDueno]).toEqual([true, false]);
    auth.usuario = { ...USUARIO, rol: "owner" };
    expect([auth.esGestor, auth.esDueno]).toEqual([true, true]);
  });

  it("iniciarSesion guarda los tokens y el usuario", async () => {
    solicitar.mockResolvedValue({ access_token: "a", refresh_token: "r", usuario: USUARIO });
    const auth = useAuthStore();
    await expect(auth.iniciarSesion({ username: "ana", password: "x" })).resolves.toEqual(USUARIO);
    expect(solicitar).toHaveBeenCalledWith("/auth/login", {
      metodo: "POST",
      cuerpo: { username: "ana", password: "x" },
      auth: false,
    });
    expect([obtenerAccess(), obtenerRefresh(), auth.usuario]).toEqual(["a", "r", USUARIO]);
  });

  it("registrar guarda los tokens y el usuario", async () => {
    solicitar.mockResolvedValue({ access_token: "a", refresh_token: "r", usuario: USUARIO });
    const auth = useAuthStore();
    await auth.registrar({ username: "ana", password: "secreta123" });
    expect(solicitar.mock.calls[0][0]).toBe("/auth/registro");
    expect(auth.usuario).toEqual(USUARIO);
  });

  it("iniciar recupera la sesión si hay refresh token", async () => {
    guardarTokens("a", "r");
    solicitar.mockResolvedValue(USUARIO);
    const auth = useAuthStore();
    await auth.iniciar();
    expect(auth.usuario).toEqual(USUARIO);
    expect(auth.listo).toBe(true);
  });

  it("iniciar limpia una sesión inválida", async () => {
    guardarTokens("a", "r");
    solicitar.mockRejectedValue(new Error("401"));
    const auth = useAuthStore();
    await auth.iniciar();
    expect(auth.usuario).toBeNull();
    expect(obtenerRefresh()).toBeNull();
    expect(auth.listo).toBe(true);
  });

  it("iniciar sin tokens no llama a la API", async () => {
    const auth = useAuthStore();
    await auth.iniciar();
    expect(solicitar).not.toHaveBeenCalled();
    expect(auth.listo).toBe(true);
  });

  it("cerrarSesion revoca el refresh y limpia aunque la API falle", async () => {
    guardarTokens("a", "r");
    solicitar.mockRejectedValue(new Error("red caída"));
    const auth = useAuthStore();
    auth.usuario = USUARIO;
    await auth.cerrarSesion();
    expect(solicitar).toHaveBeenCalledWith("/auth/logout", { metodo: "POST", cuerpo: { refresh_token: "r" } });
    expect(auth.usuario).toBeNull();
    expect(obtenerAccess()).toBeNull();
  });
});

describe("store del carrito", () => {
  const CARRITO = { items: [{ videojuego_id: 1, cantidad: 2 }], total: 20, num_articulos: 2 };

  it("cargar aplica la respuesta de la API", async () => {
    solicitar.mockResolvedValue(CARRITO);
    const carrito = useCarritoStore();
    await carrito.cargar();
    expect([carrito.items, carrito.total, carrito.numArticulos, carrito.cargado]).toEqual([CARRITO.items, 20, 2, true]);
  });

  it("cargar sin sesión no rompe", async () => {
    solicitar.mockRejectedValue(new Error("401"));
    const carrito = useCarritoStore();
    await carrito.cargar();
    expect(carrito.cargado).toBe(false);
  });

  it.each([
    ["anadir", [7, 2], "/carrito?videojuego_id=7&cantidad=2", "POST"],
    ["anadir", [7], "/carrito?videojuego_id=7&cantidad=1", "POST"],
    ["cambiarCantidad", [7, 3], "/carrito/7?cantidad=3", "PATCH"],
    ["quitar", [7], "/carrito/7", "DELETE"],
    ["vaciar", [], "/carrito", "DELETE"],
  ])("%s llama a la API correcta", async (accion, args, ruta, metodo) => {
    solicitar.mockResolvedValue(CARRITO);
    const carrito = useCarritoStore();
    await carrito[accion](...args);
    expect(solicitar).toHaveBeenCalledWith(ruta, { metodo });
    expect(carrito.numArticulos).toBe(2);
  });

  it("limpiar deja el carrito vacío", () => {
    const carrito = useCarritoStore();
    carrito.aplicar(CARRITO);
    carrito.limpiar();
    expect([carrito.items, carrito.total, carrito.numArticulos, carrito.cargado]).toEqual([[], 0, 0, false]);
  });
});
