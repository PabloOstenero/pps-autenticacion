import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { API, alExpirarSesion, solicitar } from "../../src/api";
import { guardarTokens, obtenerAccess, obtenerRefresh } from "../../src/tokens";

/** Respuesta falsa de fetch. */
function respuesta(status, cuerpo) {
  return {
    status,
    ok: status >= 200 && status < 300,
    json: cuerpo === undefined ? () => Promise.reject(new Error("sin cuerpo")) : () => Promise.resolve(cuerpo),
  };
}

let fetchMock;

beforeEach(() => {
  localStorage.clear();
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  alExpirarSesion(null);
});

afterEach(() => vi.unstubAllGlobals());

describe("solicitar", () => {
  it("usa la URL de la API y añade el Bearer si hay sesión", async () => {
    guardarTokens("acc", "ref");
    fetchMock.mockResolvedValue(respuesta(200, [{ id: 1 }]));

    await expect(solicitar("/videojuegos")).resolves.toEqual([{ id: 1 }]);
    const [url, opciones] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API}/videojuegos`);
    expect(opciones.method).toBe("GET");
    expect(opciones.headers.Authorization).toBe("Bearer acc");
    expect(opciones.body).toBeUndefined();
  });

  it("no envía el token en peticiones públicas (auth: false)", async () => {
    guardarTokens("acc", "ref");
    fetchMock.mockResolvedValue(respuesta(200, {}));
    await solicitar("/auth/login", { metodo: "POST", cuerpo: { a: 1 }, auth: false });
    const [, opciones] = fetchMock.mock.calls[0];
    expect(opciones.headers.Authorization).toBeUndefined();
    expect(opciones.headers["Content-Type"]).toBe("application/json");
    expect(opciones.body).toBe(JSON.stringify({ a: 1 }));
  });

  it("devuelve null en 204", async () => {
    fetchMock.mockResolvedValue(respuesta(204));
    await expect(solicitar("/auth/logout", { metodo: "POST" })).resolves.toBeNull();
  });

  it("lanza el detalle que devuelve la API", async () => {
    fetchMock.mockResolvedValue(respuesta(409, { detail: "Sin stock" }));
    await expect(solicitar("/pedidos", { metodo: "POST" })).rejects.toThrow("Sin stock");
  });

  it("formatea los errores de validación 422 de FastAPI", async () => {
    fetchMock.mockResolvedValue(
      respuesta(422, { detail: [{ loc: ["body", "password"], msg: "too short" }, { msg: "otro" }] }),
    );
    await expect(solicitar("/auth/registro", { metodo: "POST" })).rejects.toThrow("password: too short · : otro");
  });

  it("usa un mensaje genérico si no hay cuerpo", async () => {
    fetchMock.mockResolvedValue(respuesta(500));
    await expect(solicitar("/x")).rejects.toThrow("Error 500");
  });

  it("con 401 refresca el token, lo rota y reintenta una vez", async () => {
    guardarTokens("caducado", "ref1");
    fetchMock
      .mockResolvedValueOnce(respuesta(401, { detail: "caducado" }))
      .mockResolvedValueOnce(respuesta(200, { access_token: "nuevo", refresh_token: "ref2" }))
      .mockResolvedValueOnce(respuesta(200, { username: "ana" }));

    await expect(solicitar("/auth/me")).resolves.toEqual({ username: "ana" });
    expect(fetchMock.mock.calls[1][0]).toBe(`${API}/auth/refresh`);
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ refresh_token: "ref1" });
    expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe("Bearer nuevo");
    expect(obtenerAccess()).toBe("nuevo");
    expect(obtenerRefresh()).toBe("ref2");
  });

  it("si el refresco falla, borra la sesión y avisa", async () => {
    const alExpirar = vi.fn();
    alExpirarSesion(alExpirar);
    guardarTokens("caducado", "revocado");
    fetchMock.mockResolvedValueOnce(respuesta(401, {})).mockResolvedValueOnce(respuesta(401, {}));

    await expect(solicitar("/carrito")).rejects.toThrow("Sesión caducada");
    expect(alExpirar).toHaveBeenCalledOnce();
    expect(obtenerAccess()).toBeNull();
    expect(obtenerRefresh()).toBeNull();
  });

  it("si el refresco falla sin callback registrado, solo lanza el error", async () => {
    guardarTokens("caducado", "revocado");
    fetchMock.mockResolvedValueOnce(respuesta(401, {})).mockResolvedValueOnce(respuesta(401, {}));
    await expect(solicitar("/carrito")).rejects.toThrow("Sesión caducada");
  });

  it("no entra en bucle: el reintento no vuelve a refrescar", async () => {
    guardarTokens("caducado", "ref1");
    fetchMock
      .mockResolvedValueOnce(respuesta(401, {}))
      .mockResolvedValueOnce(respuesta(200, { access_token: "nuevo", refresh_token: "ref2" }))
      .mockResolvedValueOnce(respuesta(401, { detail: "sigue sin valer" }));

    await expect(solicitar("/auth/me")).rejects.toThrow("sigue sin valer");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("sin refresh token no intenta refrescar", async () => {
    fetchMock.mockResolvedValue(respuesta(401, { detail: "No autenticado" }));
    await expect(solicitar("/auth/me")).rejects.toThrow("No autenticado");
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("varias peticiones caducadas comparten un único refresco (single-flight)", async () => {
    guardarTokens("caducado", "ref1");
    let resolverRefresco;
    fetchMock.mockImplementation((url, opciones) => {
      if (url.endsWith("/auth/refresh")) {
        return new Promise((r) => {
          resolverRefresco = () => r(respuesta(200, { access_token: "nuevo", refresh_token: "ref2" }));
        });
      }
      return Promise.resolve(
        opciones.headers.Authorization === "Bearer nuevo" ? respuesta(200, { ok: true }) : respuesta(401, {}),
      );
    });

    const peticiones = [solicitar("/a"), solicitar("/b"), solicitar("/c")];
    await vi.waitFor(() => expect(resolverRefresco).toBeTypeOf("function"));
    resolverRefresco();

    await expect(Promise.all(peticiones)).resolves.toEqual([{ ok: true }, { ok: true }, { ok: true }]);
    const refrescos = fetchMock.mock.calls.filter(([url]) => url.endsWith("/auth/refresh"));
    expect(refrescos).toHaveLength(1);
  });
});
