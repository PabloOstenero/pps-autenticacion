import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import router from "../../src/router";
import { useAuthStore } from "../../src/stores/auth";

// Las guardas del router reflejan el RBAC del backend (que es quien manda).
async function ir(ruta) {
  await router.push(ruta);
  return router.currentRoute.value.name;
}

function comoRol(rol) {
  useAuthStore().usuario = rol ? { username: "ana", rol } : null;
}

describe("guardas del router", () => {
  beforeEach(async () => {
    // jsdom no implementa scrollTo (lo usa scrollBehavior del router).
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    setActivePinia(createPinia());
    comoRol(null);
    await router.push("/acceso");
  });

  it("sin sesión todo redirige al acceso", async () => {
    for (const ruta of ["/tienda", "/carrito", "/publicar", "/usuarios"]) {
      expect(await ir(ruta)).toBe("acceso");
    }
  });

  it("con sesión, /acceso redirige a la tienda", async () => {
    comoRol("client");
    await ir("/carrito"); // salimos de /acceso para que la navegación sea real
    expect(await ir("/acceso")).toBe("tienda");
  });

  it("la raíz y las rutas desconocidas llevan a la tienda", async () => {
    comoRol("client");
    expect(await ir("/")).toBe("tienda");
    expect(await ir("/no-existe")).toBe("tienda");
  });

  it("client no entra en rutas de gestión", async () => {
    comoRol("client");
    expect(await ir("/carrito")).toBe("carrito");
    expect(await ir("/publicar")).toBe("tienda");
    expect(await ir("/pedidos-tienda")).toBe("tienda");
    expect(await ir("/usuarios")).toBe("tienda");
  });

  it("staff gestiona pero no administra usuarios", async () => {
    comoRol("staff");
    expect(await ir("/publicar")).toBe("publicar");
    expect(await ir("/pedidos-tienda")).toBe("pedidos-tienda");
    expect(await ir("/usuarios")).toBe("tienda");
  });

  it("owner entra en todo", async () => {
    comoRol("owner");
    expect(await ir("/usuarios")).toBe("usuarios");
    expect(await ir("/publicar")).toBe("publicar");
  });
});
