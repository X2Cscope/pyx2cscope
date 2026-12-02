// Channel colours (8 scope/stream channels), readable on dark and light backgrounds.
export const CHANNEL_COLORS = ["#ff6b5e", "#4fa8ff", "#3fcf8e", "#f2c14e", "#c77dff", "#2ad1d1", "#ff9f43", "#ff7eb6"];

export const channelColor = (index: number) => CHANNEL_COLORS[index % CHANNEL_COLORS.length];
