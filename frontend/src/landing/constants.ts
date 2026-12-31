export const WA_NUMBER = "5493644587317";
export const WA_LINK = `https://wa.me/${WA_NUMBER}`;

export const CONTACT = {
  address: "Buenos Aires 48, Quitilipi",
  phone: "+ 549 364 – 4587317",
  email: "administracion@connectsrl.ar",
} as const;

export const BENEFITS = [
  {
    id: "speed",
    icon: "/img/icon-lightning.png",
    title: "Velocidad real",
    desc: "Sin letra chica. Lo que contratás es lo que recibís.",
  },
  {
    id: "stable",
    icon: "/img/icon-signal.png",
    title: "Conexión estable",
    desc: "Sin cortes ni interrupciones. Internet que acompaña tu rutina.",
  },
  {
    id: "network",
    icon: "/img/icon-cable.png",
    title: "Red FTTH",
    desc: "Fibra óptica directo a tu hogar, de punta a punta.",
  },
  {
    id: "support",
    icon: "/img/icon-headset.png",
    title: "Soporte local",
    desc: "Atención cercana, rápida y resolutiva. Sin call center.",
  },
] as const;

export const WIFI_SPOTS = [
  { id: "verde", name: "Espacio Verde", detail: "WiFi libre para conectarte al aire libre." },
  { id: "plaza", name: "Plaza Central", detail: "WiFi libre en el corazón de Quitilipi." },
] as const;

export const FAQ_ITEMS = [
  {
    id: "q1",
    question: "¿Cómo me conecto a Connect?",
    answer:
      "Escribinos por WhatsApp o visitanos en Buenos Aires 48, Quitilipi. Te asesoramos y coordinamos la instalación sin costo adicional.",
  },
  {
    id: "q2",
    question: "¿La velocidad que contrato es la que recibo?",
    answer:
      "Sí. Connect garantiza velocidad real sin letra chica. Lo que contratás es lo que recibís, medido en condiciones normales de uso.",
  },
  {
    id: "q3",
    question: "¿Cuáles son los puntos de WiFi libre?",
    answer:
      "Actualmente contamos con dos puntos de acceso gratuito: Espacio Verde y Plaza Central, ambos en Quitilipi.",
  },
  {
    id: "q4",
    question: "¿Cómo es el soporte técnico?",
    answer:
      "Tenemos soporte local con atención personalizada. Podés comunicarte por WhatsApp, teléfono o correo. Resolvemos rápido y sin derivarte a call centers.",
  },
  {
    id: "q5",
    question: "¿Puedo mejorar mi plan actual?",
    answer:
      "Sí. Si ya sos cliente podés hacer el upgrade al plan superior sin penalidades. Consultanos y te explicamos cómo.",
  },
] as const;

export function waPlanLink(planName: string) {
  return `${WA_LINK}?text=${encodeURIComponent(`Hola, quiero consultar el plan ${planName} de Connect.`)}`;
}
