// Options of the browser client. The server list of the Multiplayer screen replaces the default one.
// The addresses are built from the host of the page, so they work on the LAN and through a tunnel.
// Each server answers its WebSocket on its own path of the same host (see ingress.yaml).
window.eaglercraftXOpts = () => {
  const host = (location.protocol === "https:" ? "wss://" : "ws://") + location.host;
  return {
    lang: "en_US",
    servers: [
      { addr: host + "/", name: "Main" },
      { addr: host + "/server-2012", name: "Server 2012" },
      { addr: host + "/server-2013", name: "Server 2013" },
      { addr: host + "/server-2014", name: "Server 2014" },
      { addr: host + "/mostwanted", name: "MostWantedWorld" },
      { addr: host + "/creative", name: "Creative (flat)" },
    ],
  };
};
