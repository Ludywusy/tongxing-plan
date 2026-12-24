import 'package:flutter/material.dart';

/// Warm paper, slate blue and small brass accents for the light interface.
class AppColors {
  AppColors._();

  static const ink = Color(0xFF283545);
  static const brand = Color(0xFF47658A);
  static const inkSoft = Color(0xFF425E7C);
  static const sky = Color(0xFFEDF3F9);
  static const accentSoft = Color(0xFFDFEAF6);
  static const success = Color(0xFF426965);
  static const successSoft = Color(0xFFE9F3F1);
  static const amber = Color(0xFF865B32);
  static const amberSoft = Color(0xFFFAF2E6);
  static const coral = Color(0xFFB1454C);
  static const coralSoft = Color(0xFFFBEFEE);
  static const coralDark = Color(0xFF973D46);
  static const gold = Color(0xFFAA7541);
  static const warmAccent = Color(0xFFC58649);
  static const warmSoft = Color(0xFFF9EFE1);
  static const paper = Color(0xFFFAF9F6);
  static const surface = Colors.white;
  static const muted = Color(0xFF606C7B);
  static const line = Color(0xFFE4E5E6);

  static const skyLine = Color(0xFFCCDCEB);
  static const field = Color(0xFFFBFCFD);
  static const fieldLine = Color(0xFFD4DCE5);
  static const roseLine = Color(0xFFECCFD0);
  static const sandLine = Color(0xFFEAD9BF);
  static const lime = accentSoft;
  static const limeSoft = successSoft;

  static Color avatarColor(String id) => switch (id) {
        'm01' => const Color(0xFFF6E1D5),
        'm02' => const Color(0xFFDCE7F4),
        'm03' => const Color(0xFFE8E2F1),
        'm04' => const Color(0xFFF6EACF),
        _ => const Color(0xFFE3E7EC),
      };
}

ThemeData buildAppTheme() {
  final base = ThemeData(
    useMaterial3: true,
    scaffoldBackgroundColor: AppColors.paper,
    colorScheme: ColorScheme.fromSeed(
      seedColor: AppColors.brand,
      primary: AppColors.brand,
      onPrimary: Colors.white,
      primaryContainer: AppColors.accentSoft,
      onPrimaryContainer: AppColors.inkSoft,
      secondary: AppColors.inkSoft,
      secondaryContainer: AppColors.accentSoft,
      onSecondaryContainer: AppColors.inkSoft,
      tertiary: AppColors.amber,
      tertiaryContainer: AppColors.warmSoft,
      onTertiaryContainer: AppColors.amber,
      onSurface: AppColors.ink,
      onSurfaceVariant: AppColors.muted,
      surfaceContainerLowest: AppColors.surface,
      surfaceContainerLow: AppColors.paper,
      surfaceContainer: AppColors.surface,
      surfaceContainerHigh: AppColors.paper,
      surfaceContainerHighest: AppColors.sky,
      outlineVariant: AppColors.line,
      outline: AppColors.muted,
      surfaceTint: Colors.transparent,
      surface: AppColors.surface,
      error: AppColors.coral,
    ),
  );

  return base.copyWith(
    textTheme: base.textTheme.apply(
      bodyColor: AppColors.ink,
      displayColor: AppColors.ink,
    ),
    iconTheme: const IconThemeData(color: AppColors.inkSoft),
    appBarTheme: const AppBarTheme(
      backgroundColor: AppColors.surface,
      foregroundColor: AppColors.ink,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0.5,
      titleTextStyle: TextStyle(
        color: AppColors.ink,
        fontSize: 17,
        fontWeight: FontWeight.w700,
      ),
    ),
    dividerColor: AppColors.line,
    dividerTheme: const DividerThemeData(color: AppColors.line, thickness: 1),
    progressIndicatorTheme: const ProgressIndicatorThemeData(
      color: AppColors.brand,
      linearTrackColor: AppColors.accentSoft,
    ),
    dialogTheme: const DialogThemeData(
      elevation: 2,
      backgroundColor: AppColors.surface,
      surfaceTintColor: Colors.transparent,
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: AppColors.field,
      prefixIconColor: AppColors.inkSoft,
      labelStyle: const TextStyle(color: AppColors.muted, fontSize: 14),
      hintStyle: const TextStyle(color: AppColors.muted, fontSize: 14),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: AppColors.fieldLine),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: AppColors.fieldLine),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: AppColors.brand, width: 1.5),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: AppColors.brand,
        foregroundColor: Colors.white,
        disabledBackgroundColor: const Color(0xFFE9EDF2),
        disabledForegroundColor: AppColors.muted,
        minimumSize: const Size(0, 44),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: AppColors.ink,
        side: const BorderSide(color: AppColors.line),
        backgroundColor: AppColors.surface,
        minimumSize: const Size(0, 42),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
      ),
    ),
    chipTheme: base.chipTheme.copyWith(
      backgroundColor: AppColors.field,
      selectedColor: AppColors.accentSoft,
      checkmarkColor: AppColors.brand,
      side: const BorderSide(color: AppColors.line),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
      labelStyle: const TextStyle(
        color: AppColors.ink,
        fontSize: 12,
        fontWeight: FontWeight.w500,
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: AppColors.surface,
      surfaceTintColor: Colors.transparent,
      indicatorColor: AppColors.sky,
      iconTheme: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return IconThemeData(
          color: selected ? AppColors.brand : AppColors.muted,
          size: 22,
        );
      }),
      labelTextStyle: WidgetStateProperty.resolveWith((states) {
        final selected = states.contains(WidgetState.selected);
        return TextStyle(
          color: selected ? AppColors.brand : AppColors.muted,
          fontSize: 11,
          fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
        );
      }),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: AppColors.sky,
      actionTextColor: AppColors.brand,
      contentTextStyle: const TextStyle(color: AppColors.ink, fontSize: 13),
      behavior: SnackBarBehavior.floating,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: AppColors.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
    ),
  );
}

/// App brand icon backed by the uploaded warm-orange companion-map artwork.
class AppBrandMark extends StatelessWidget {
  const AppBrandMark({this.size = 36, super.key});

  final double size;

  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(size * .24),
          border: Border.all(color: AppColors.line),
          boxShadow: const [
            BoxShadow(
              color: Color(0x0B76543B),
              blurRadius: 8,
              offset: Offset(0, 2),
            ),
          ],
        ),
        clipBehavior: Clip.antiAlias,
        child: Image.asset(
          'assets/app-icon.png',
          width: size,
          height: size,
          fit: BoxFit.cover,
        ),
      );
}

class AppCard extends StatelessWidget {
  const AppCard({
    required this.child,
    this.padding = const EdgeInsets.all(15),
    this.borderColor,
    this.borderWidth = 1,
    this.gradient,
    this.backgroundColor,
    this.radius = 16,
    super.key,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? borderColor;
  final double borderWidth;
  final Gradient? gradient;
  final Color? backgroundColor;
  final double radius;

  @override
  Widget build(BuildContext context) => Container(
        padding: padding,
        decoration: BoxDecoration(
          color:
              gradient == null ? (backgroundColor ?? AppColors.surface) : null,
          gradient: gradient,
          borderRadius: BorderRadius.circular(radius),
          border: Border.all(
            color: borderColor ?? AppColors.line,
            width: borderWidth,
          ),
          boxShadow: const [
            BoxShadow(
              color: Color(0x06233247),
              blurRadius: 10,
              offset: Offset(0, 2),
            ),
          ],
        ),
        child: child,
      );
}

class AppPill extends StatelessWidget {
  const AppPill({
    required this.label,
    this.backgroundColor = AppColors.sky,
    this.foregroundColor = AppColors.inkSoft,
    this.icon,
    this.fontSize = 11,
    super.key,
  });

  final String label;
  final Color backgroundColor;
  final Color foregroundColor;
  final IconData? icon;
  final double fontSize;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
        decoration: BoxDecoration(
          color: backgroundColor,
          borderRadius: BorderRadius.circular(6),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (icon != null) ...[
              Icon(icon, size: fontSize + 2, color: foregroundColor),
              const SizedBox(width: 4),
            ],
            Text(
              label,
              style: TextStyle(
                color: foregroundColor,
                fontSize: fontSize,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
        ),
      );
}

class ScoreBadge extends StatelessWidget {
  const ScoreBadge({required this.score, this.caption = '匹配分', super.key});

  final int score;
  final String caption;

  @override
  Widget build(BuildContext context) {
    final bg = score >= 80
        ? AppColors.successSoft
        : score >= 55
            ? AppColors.amberSoft
            : AppColors.coralSoft;
    final fg = score >= 80
        ? AppColors.success
        : score >= 55
            ? AppColors.amber
            : AppColors.coralDark;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: fg.withValues(alpha: .22)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            '$score',
            style: TextStyle(
              color: fg,
              fontSize: 15,
              fontWeight: FontWeight.w800,
              height: 1,
            ),
          ),
          const SizedBox(width: 4),
          Text(
            caption,
            style: TextStyle(
              color: fg,
              fontSize: 10,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
  }
}

class AppPhaseStepper extends StatelessWidget {
  const AppPhaseStepper({required this.currentStep, super.key});

  /// 0-based index among the 4 steps: 0=填偏好, 1=挑路线, 2=齐确认, 3=出发.
  final int currentStep;

  static const _labels = ['填偏好', '挑路线', '齐确认', '出发'];

  @override
  Widget build(BuildContext context) => AppCard(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        radius: 12,
        child: Row(
          children: [
            for (var i = 0; i < _labels.length; i++) ...[
              Expanded(
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Container(
                      width: 19,
                      height: 19,
                      decoration: BoxDecoration(
                        color: i < currentStep
                            ? AppColors.success
                            : i == currentStep
                                ? AppColors.brand
                                : AppColors.paper,
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: i <= currentStep
                              ? (i == currentStep
                                  ? AppColors.brand
                                  : AppColors.success)
                              : AppColors.line,
                        ),
                      ),
                      child: Center(
                        child: i < currentStep
                            ? const Icon(Icons.check,
                                size: 11, color: Colors.white)
                            : Text(
                                '${i + 1}',
                                style: TextStyle(
                                  color: i == currentStep
                                      ? Colors.white
                                      : AppColors.muted,
                                  fontSize: 10,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                      ),
                    ),
                    const SizedBox(width: 4),
                    Flexible(
                      child: Text(
                        _labels[i],
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          color: i <= currentStep
                              ? AppColors.ink
                              : AppColors.muted,
                          fontSize: 11,
                          fontWeight: i == currentStep
                              ? FontWeight.w700
                              : FontWeight.w500,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              if (i < _labels.length - 1)
                Container(
                  width: 10,
                  height: 1,
                  color: i < currentStep ? AppColors.success : AppColors.line,
                ),
            ],
          ],
        ),
      );
}

class AppMemberAvatar extends StatelessWidget {
  const AppMemberAvatar({
    required this.name,
    required this.color,
    this.size = 36,
    this.completed = false,
    this.showBadge = false,
    super.key,
  });

  final String name;
  final Color color;
  final double size;
  final bool completed;
  final bool showBadge;

  @override
  Widget build(BuildContext context) {
    final initial = name.trim().isEmpty ? '?' : name.trim().substring(0, 1);
    return SizedBox(
      width: size,
      height: size,
      child: Stack(
        clipBehavior: Clip.none,
        children: [
          Container(
            width: size,
            height: size,
            decoration: BoxDecoration(
              color: color,
              shape: BoxShape.circle,
              border: Border.all(
                color: Colors.white.withValues(alpha: .9),
                width: 1.5,
              ),
            ),
            child: Center(
              child: Text(
                initial,
                style: TextStyle(
                  color: AppColors.ink,
                  fontWeight: FontWeight.w700,
                  fontSize: size * .37,
                ),
              ),
            ),
          ),
          if (showBadge)
            Positioned(
              right: -2,
              bottom: -2,
              child: Container(
                width: size * .4,
                height: size * .4,
                decoration: BoxDecoration(
                  color: completed ? AppColors.success : AppColors.surface,
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white, width: 1.5),
                ),
                child: Icon(
                  completed ? Icons.check : Icons.schedule,
                  size: size * .24,
                  color: completed ? Colors.white : AppColors.muted,
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// A small view across the Yellow River, drawn at the card's native resolution.
class RiverView extends StatelessWidget {
  const RiverView({super.key});

  @override
  Widget build(BuildContext context) => const IgnorePointer(
        child: RepaintBoundary(child: CustomPaint(painter: _RiverPainter())),
      );
}

class _RiverPainter extends CustomPainter {
  const _RiverPainter();

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    canvas.scale(size.width / 200, size.height / 106);
    final brush = Paint()..strokeCap = StrokeCap.round;
    void line(double x, double y, double x2, double y2, double w, Color c) {
      brush
        ..color = c
        ..strokeWidth = w
        ..style = PaintingStyle.stroke;
      canvas.drawLine(Offset(x, y), Offset(x2, y2), brush);
    }

    const steel = Color(0xFF708BA4);
    const light = Color(0xFFB2C7D7);
    const reflection = Color(0xFFCCDCE5);
    const gold = Color(0xFFE7B778);
    canvas.drawCircle(
        const Offset(134, 30), 15.5, brush..color = const Color(0xFFF3CEA1));
    final distant = Path()
      ..moveTo(4, 70)
      ..quadraticBezierTo(30, 64, 56, 43)
      ..quadraticBezierTo(64, 37, 75, 42)
      ..quadraticBezierTo(88, 46, 99, 34)
      ..quadraticBezierTo(104, 29, 114, 36)
      ..quadraticBezierTo(134, 52, 146, 45)
      ..quadraticBezierTo(168, 34, 177, 30)
      ..lineTo(200, 39)
      ..lineTo(200, 72)
      ..close();
    canvas.drawPath(distant, brush..color = const Color(0xFFE2EAF0));
    final hills = Path()
      ..moveTo(10, 72)
      ..quadraticBezierTo(49, 50, 64, 55)
      ..quadraticBezierTo(85, 61, 105, 49)
      ..quadraticBezierTo(118, 43, 134, 50)
      ..cubicTo(149, 55, 163, 34, 180, 36)
      ..lineTo(200, 27)
      ..lineTo(200, 73)
      ..close();
    canvas.drawPath(hills, brush..color = const Color(0xFFCFDFE8));
    final bank = Path()
      ..moveTo(68, 72)
      ..cubicTo(109, 69, 129, 51, 148, 55)
      ..cubicTo(166, 57, 179, 45, 200, 43)
      ..lineTo(200, 74)
      ..close();
    canvas.drawPath(bank, brush..color = const Color(0xFFB5CBDC));
    // A stepped pagoda on the ridge.
    line(171, 18, 171, 39, 1.1, steel);
    for (var i = 0; i < 5; i++) {
      final y = 23.0 + 3 * i, half = 2.6 + i * 0.64;
      line(171 - half, y, 171 + half, y, 1, steel);
      line(171 - half * .7, y, 171, y - 2, .8, steel);
      line(171 + half * .7, y, 171, y - 2, .8, steel);
      line(171, y + 1, 171, y + 2.4, half * .86, steel);
    }
    for (final p in [
      const Offset(73, 27),
      const Offset(85, 22),
      const Offset(97, 26)
    ]) {
      line(p.dx - 3.5, p.dy - 1.6, p.dx, p.dy + .6, .95, steel);
      line(p.dx, p.dy + .6, p.dx + 3.1, p.dy - 2.1, .95, steel);
    }
    // Five truss spans and their reflections.
    line(12, 74, 198, 74, 1.7, steel);
    line(20, 71.5, 196, 71.5, .7, steel);
    for (var i = 0; i < 5; i++) {
      final x = 22.0 + i * 34;
      for (var j = 0; j < 8; j++) {
        final a = x + j * 4.25, b = a + 4.25;
        double top(double n) => 71 - 10.5 * (1 - ((n - 4) * (n - 4) / 16));
        line(a, top(j.toDouble()), b, top(j + 1.0), 1.1, steel);
        line(a, 71, a, top(j.toDouble()), .5, steel);
        line(a, j.isEven ? 71 : top(j.toDouble()), b,
            j.isEven ? top(j + 1.0) : 71, .55, steel);
      }
      line(x, 75, x, 80, 2.6, steel);
      line(x - 3, 81, x + 5, 81, .9, light);
      line(x + 4, 84, x + 20, 84, .8, reflection);
      line(x + 8, 87, x + 26, 87, .8, reflection);
    }
    line(4, 79, 194, 79, .5, light);
    line(35, 92, 96, 92, .8, reflection);
    line(88, 97, 151, 97, .85, reflection);
    line(125, 84, 143, 84, 1.2, gold);
    line(116, 89, 139, 89, 1.2, gold);
    line(130, 93, 148, 93, .8, gold);
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _RiverPainter oldDelegate) => false;
}
