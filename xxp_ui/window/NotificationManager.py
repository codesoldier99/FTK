from PyQt5.QtWidgets import QLabel

class NotificationManager:
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super().__new__(cls, *args, **kwargs)
            # print(f"创建 NotificationManager 实例，ID: {id(cls._instance)}")
        return cls._instance

    def __init__(self):
        if not hasattr(self, 'notification_label'):  # 避免重复初始化
            self.notification_label = None
        if not hasattr(self, 'sticky'):
            self.sticky = ""

    def set_sticky(self, text: str):
        """常驻后缀（如相机质量预警）：之后每条通知后面都会带上，直到被替换或清空。"""
        self.sticky = str(text or "")
        if self.notification_label:
            try:
                cur = self.notification_label.text().split("  ｜  ")[0]
                self.show_notification(cur)
            except Exception:
                pass

    def set_notification_label(self, label: QLabel):
        """设置通知栏的 QLabel"""
        self.notification_label = label
        # print(f"设置 notification_label: {self.notification_label}, 实例 ID: {id(self)}")

    def show_notification(self, message: str):
        """显示通知（不刷屏打印，避免影响性能）"""
        if self.notification_label:
            try:
                msg = str(message)
                if self.sticky:
                    msg = f"{msg}  ｜  {self.sticky}"
                self.notification_label.setText(msg[:500])
            except Exception as e:
                print(f"[notify] setText failed: {e}")
        else:
            print(f"[notify] {str(message)[:200]}")

notification_manager = NotificationManager()