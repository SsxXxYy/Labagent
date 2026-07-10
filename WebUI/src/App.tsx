import { useState } from "react";
import ChatPanel from "./ChatPanel";
import RainOverlay from "./RainOverlay";
import SunnyOverlay from "./SunnyOverlay";
import NightOverlay from "./NightOverlay";
import SunRayOverlay from "./SunRayOverlay";
import CloudyOverlay from "./CloudyOverlay";
import type { WeatherType } from "./weatherTheme";
import type { InstrumentDevice } from "./useWebSocket";

// ponytail: overlay map
const overlayMap: Partial<Record<WeatherType, React.FC<{isScrolling?: boolean}>>> = {
  rain: RainOverlay,
  clear: SunRayOverlay,
  sunrise: SunnyOverlay,
  sunset: SunnyOverlay,
  cloudy: CloudyOverlay,
  night: NightOverlay,
};

export default function App() {
  const [weather, setWeather] = useState<WeatherType | null>("rain");
  const [isScrolling, setIsScrolling] = useState(false);
  const [instrumentDevices, setInstrumentDevices] = useState<InstrumentDevice[]>([]);
  const Overlay = weather ? overlayMap[weather] : null;

  return (
    <>
      {Overlay && <Overlay isScrolling={isScrolling} />}
      <ChatPanel
        onWeather={(w) => setWeather(w as WeatherType)}
        onScrolling={setIsScrolling}
        weather={weather}
        instrumentDevices={instrumentDevices}
        onInstrumentState={setInstrumentDevices}
      />
    </>
  );
}
