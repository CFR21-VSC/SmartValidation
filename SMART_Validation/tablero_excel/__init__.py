"""Tablero de trazabilidad (Excel): libro de calidad que arma el servidor con los datos del proyecto.

  motor.py       acceso a las funciones de lectura del motor de coherencia (sin copiar su logica)
  modelo.py      datos del proyecto -> modelo de trazabilidad (funciones puras, sin base ni red)
  libro.py       modelo -> libro de openpyxl (hojas, graficos, formato)
  proteccion.py  contrasena al azar, proteccion de hojas y del libro, huella
  carga.py       base de datos -> datos de entrada del modelo (solo lectura)
  emision.py     arma, protege, calcula la huella y registra la emision; verifica huellas

Sin modelo de IA. Nada de este paquete escribe en la base salvo el registro de auditoria de `emision`.
"""
