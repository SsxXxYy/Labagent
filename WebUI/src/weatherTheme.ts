// ponytail: weather → UI theme mapping, single source of truth
export type WeatherType = "clear" | "rain" | "cloudy" | "snow" | "sunrise" | "sunset" | "night";

// Radial gradients — light source positioned per weather logic
export const bgGradient: Record<string, string> = {
  // 朝霞: 太阳在屏幕左下外，只漏金光余晖→暖粉→蓝靛
  sunrise: "radial-gradient(ellipse at -5% 108%, #f8e898 0%, #d8a880 25%, #2a3860 100%)",
  // 白天: 太阳在顶部上方，光线洒下
  clear:   "radial-gradient(ellipse at 60% -12%, #c8dce8 0%, #5b9ec8 55%, #2b5898 100%)",
  // 晚霞: 太阳在右下屏幕外，赤霞余晖→暗紫褐
  sunset:  "radial-gradient(ellipse at 105% 108%, #e08050 0%, #9b4558 40%, #1a1e3a 100%)",
  // 夜晚: 暗淡月光右上
  night:   "radial-gradient(ellipse at 70% 20%, #1a2440 0%, #0f1830 60%, #080d1a 100%)",
  // 阴天: 厚云层→暖灰→微光透出
  cloudy:  "linear-gradient(to bottom, #252a38 0%, #3e4455 50%, #585e6c 100%)",
  // 雨天: 风暴顶→冷雨幕→湿暗底
  rain: "linear-gradient(to bottom, #1a1e28 0%, #2e3340 50%, #454a56 100%)",
  // 雪天: 银白漫射光从顶部洒下
  snow:    "radial-gradient(ellipse at 50% 8%, #c8d0dc 0%, #8795ab 50%, #5a6378 100%)",
};

export const defaultWeather = "cloudy";
