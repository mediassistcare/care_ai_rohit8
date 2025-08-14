from flask import Flask, render_template, request, jsonify, session, redirect
from openai import OpenAI
import json
import base64
from datetime import datetime
import os
import tempfile
import uuid
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Debug: Check what API key is loaded
api_key_from_env = os.getenv('OPENAI_API_KEY')
print(f"DEBUG: API key from .env: {api_key_from_env[:15] if api_key_from_env else 'None'}...")

app = Flask(__name__)
app.secret_key = 'your-secure-secret-key-2024'  # Change this to a secure secret key

# Configure OpenAI client
openai_client = OpenAI(api_key=api_key_from_env)

# File storage functions for patient data
APP_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'care_app_data')
os.makedirs(APP_DATA_DIR, exist_ok=True)

def get_session_file_path():
    """Get the file path for storing session data"""
    session_id = session.get('session_id')
    if not session_id:
        session_id = str(uuid.uuid4())
        session['session_id'] = session_id
    return os.path.join(APP_DATA_DIR, f'patient_data_{session_id}.json')

def save_patient_data(patient_data):
    """Save patient data to temporary file"""
    try:
        file_path = get_session_file_path()
        with open(file_path, 'w') as f:
            json.dump(patient_data, f, indent=2)
        print(f"DEBUG: Saved patient data to {file_path}")
        return True
    except Exception as e:
        print(f"ERROR: Failed to save patient data: {str(e)}")
        return False

def load_patient_data():
    """Load patient data from temporary file"""
    try:
        file_path = get_session_file_path()
        if os.path.exists(file_path):
            with open(file_path, 'r') as f:
                data = json.load(f)
            print(f"DEBUG: Loaded patient data from {file_path}")
            return data
        else:
            print(f"DEBUG: No patient data file found at {file_path}")
            return {}
    except Exception as e:
        print(f"ERROR: Failed to load patient data: {str(e)}")
        return {}

def clear_patient_data():
    """Clear patient data file"""
    try:
        file_path = get_session_file_path()
        if os.path.exists(file_path):
            os.remove(file_path)
            print(f"DEBUG: Cleared patient data file {file_path}")
        return True
    except Exception as e:
        print(f"ERROR: Failed to clear patient data: {str(e)}")
        return False

# Error handlers for AJAX requests
@app.errorhandler(404)
def not_found_error(error):
    # Handle favicon requests and other 404s gracefully
    if request.path == '/favicon.ico':
        return '', 204  # No content response for favicon
    if request.is_json or request.path.startswith('/save') or request.path.startswith('/generate'):
        return jsonify({'success': False, 'error': 'Endpoint not found'}), 404
    return redirect('/')  # Redirect to home page instead of using missing 404.html

@app.errorhandler(500)
def internal_error(error):
    if request.is_json or request.path.startswith('/save') or request.path.startswith('/generate'):
        return jsonify({'success': False, 'error': 'Internal server error'}), 500
    return jsonify({'success': False, 'error': 'Internal server error'}), 500

@app.errorhandler(Exception)
def handle_exception(e):
    if request.is_json or request.path.startswith('/save') or request.path.startswith('/generate'):
        return jsonify({'success': False, 'error': str(e)}), 500
    # For non-AJAX requests, let Flask handle it normally
    raise e

def initialize_session():
    """Initialize comprehensive medical session"""
    try:
        if 'patient_data' not in session:
            print("Initializing new patient session")
            session['patient_data'] = {
                'case_category': {},         # Step 1: Case category (accident/illness)
                'registration': {},          # Step 2: Patient registration
                'vitals': {},               # Step 3: Vital signs
                'follow_up_questions': {},  # Step 4: LLM-generated follow-up
                'complaints': {},           # Step 5: Open-ended complaints
                'complaint_analysis': {},   # Step 6: LLM complaint analysis
                'diagnosis': {},            # Step 7: Final ICD diagnosis
                'session_id': datetime.now().isoformat(),
                'step_completed': 0,
                'created_at': datetime.now().isoformat(),
                'data_timestamps': {},       # Track when each step's data was last modified
                'llm_timestamps': {}         # Track when LLM responses were generated
            }
        else:
            print("Using existing patient session")
    except Exception as e:
        print(f"Error in initialize_session: {str(e)}")
        session['patient_data'] = {
            'registration': {},
            'vitals': {},
            'follow_up_questions': {},
            'complaints': {},
            'complaint_analysis': {},
            'diagnosis': {},
            'session_id': datetime.now().isoformat(),
            'step_completed': 0,
            'created_at': datetime.now().isoformat(),
            'data_timestamps': {},
            'llm_timestamps': {}
        }

def validate_session_step(required_step):
    """Validate if user has completed required steps using file storage"""
    try:
        patient_data = load_patient_data()
        if not patient_data:
            print(f"Session validation failed: no patient data found")
            return False
        
        current_step = patient_data.get('step_completed', 0)
        result = current_step >= required_step
        print(f"Session validation for step {required_step}: {result} (current step: {current_step})")
        return result
    except Exception as e:
        print(f"Error in validate_session_step: {str(e)}")
        return False

def needs_llm_regeneration(step_number):
    """Check if LLM regeneration is needed based on data changes"""
    if 'patient_data' not in session:
        return True
    
    data_timestamps = session['patient_data'].get('data_timestamps', {})
    llm_timestamps = session['patient_data'].get('llm_timestamps', {})
    
    # Always regenerate if no LLM response exists for this step
    if step_number not in llm_timestamps:
        return True
    
    llm_time = llm_timestamps.get(step_number)
    
    # Check if any prerequisite step data has changed since LLM response was generated
    prerequisite_steps = {
        4: [1, 2, 3],        # Step 4 depends on case category, registration and vitals
        5: [1, 2, 3, 4],     # Step 5 depends on case category, registration, vitals, and follow-up
        6: [1, 2, 3, 4, 5],  # Step 6 depends on all previous steps
        7: [1, 2, 3, 4, 5, 6] # Step 7 depends on all previous steps
    }
    
    for prereq_step in prerequisite_steps.get(step_number, []):
        if prereq_step in data_timestamps:
            data_time = data_timestamps[prereq_step]
            if data_time > llm_time:
                print(f"LLM regeneration needed for step {step_number}: prerequisite step {prereq_step} data changed")
                return True
    
    return False

def update_data_timestamp(step_number):
    """Update timestamp when step data is modified using file storage"""
    try:
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        if 'data_timestamps' not in patient_data:
            patient_data['data_timestamps'] = {}
        
        # Ensure step_number is always stored as string for JSON serialization
        patient_data['data_timestamps'][str(step_number)] = datetime.now().isoformat()
        save_patient_data(patient_data)
        print(f"Updated data timestamp for step {step_number}")
    except Exception as e:
        print(f"Error updating data timestamp for step {step_number}: {str(e)}")

def update_llm_timestamp(step_number):
    """Update timestamp when LLM response is generated using file storage"""
    try:
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        if 'llm_timestamps' not in patient_data:
            patient_data['llm_timestamps'] = {}
        
        # Ensure step_number is always stored as string for JSON serialization
        patient_data['llm_timestamps'][str(step_number)] = datetime.now().isoformat()
        save_patient_data(patient_data)
        print(f"Updated LLM timestamp for step {step_number}")
    except Exception as e:
        print(f"Error updating LLM timestamp for step {step_number}: {str(e)}")

def call_gpt4(prompt, context_data=None):
    """Call GPT-4 API with medical expertise"""
    try:
        system_prompt = """You are an expert medical AI assistant with comprehensive knowledge of:
        - Clinical medicine and diagnostics
        - Patient assessment and medical history taking
        - ICD-10 coding and medical terminology
        - Vital signs interpretation and medical parameters
        - Medical imaging and diagnostic procedures
        - Pharmacology and drug interactions
        - Medical guidelines and best practices

        Always provide medically accurate, evidence-based responses. Consider patient safety first.
        Format your responses clearly and professionally."""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ]
        
        if context_data:
            context_text = f"Patient Context: {json.dumps(context_data, indent=2)}"
            messages.append({"role": "user", "content": context_text})
        
        # Set the API key if not already set
        # Get API key
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            print("WARNING: OpenAI API key not found. Please set OPENAI_API_KEY environment variable.")
            raise Exception("OpenAI API key not found. Please set OPENAI_API_KEY environment variable.")
        
        print(f"DEBUG: Using API key: {api_key[:15]}...{api_key[-4:]}")
        print(f"Making API call to GPT-4 with {len(messages)} messages")
        
        # Create a fresh OpenAI client to ensure we're using the correct API key
        from openai import OpenAI
        fresh_client = OpenAI(api_key=api_key)
        
        # Use the new OpenAI API format (v1.0.0+)
        response = fresh_client.chat.completions.create(
            model="gpt-4o",
            messages=messages,
            max_tokens=2000,
            temperature=0.3
        )
        
        result = response.choices[0].message.content
        print(f"GPT-4 response received successfully: {len(result)} characters")
        return result
        
    except Exception as e:
        print(f"Error calling GPT-4: {str(e)}")
        raise e

def calculate_bmi(height, weight, height_unit='cm', weight_unit='kg'):
    """Calculate BMI from height and weight"""
    try:
        height_val = float(height)
        weight_val = float(weight)
        
        # Convert to metric if needed
        if height_unit == 'inches':
            height_val = height_val * 2.54
        if weight_unit == 'lbs':
            weight_val = weight_val * 0.453592
            
        # Calculate BMI
        height_m = height_val / 100
        bmi = weight_val / (height_m ** 2)
        return round(bmi, 1)
    except:
        return None

def generate_fallback_analysis(patient_data):
    """Generate fallback analysis when GPT-4 fails"""
    complaint_text = ""
    if patient_data.get('complaints'):
        complaint_text = patient_data['complaints'].get('raw_text', '')
    
    # Extract basic labels from complaint text
    basic_labels = []
    common_symptoms = ['pain', 'fever', 'headache', 'nausea', 'vomiting', 'fatigue', 'dizziness', 'cough', 'chest pain', 'abdominal pain']
    
    for symptom in common_symptoms:
        if symptom.lower() in complaint_text.lower():
            basic_labels.append({
                "label": symptom.capitalize(),
                "primary": symptom in ['pain', 'fever', 'headache'],
                "extracted_from": "Patient complaint text",
                "clinical_significance": f"{symptom.capitalize()} requires clinical evaluation"
            })
    
    if not basic_labels:
        basic_labels.append({
            "label": "General symptoms",
            "primary": True,
            "extracted_from": "Patient complaint text",
            "clinical_significance": "Patient-reported symptoms require medical assessment"
        })
    
    # Generate questions with proper radio button options
    questions = []
    for i, label in enumerate(basic_labels[:8]):  # Limit to 8 questions
        if 'pain' in label['label'].lower():
            questions.append({
                "question": f"How would you describe the intensity of your {label['label'].lower()}?",
                "purpose": "Assess pain severity for clinical evaluation",
                "category": "symptom_analysis",
                "options": [
                    {"value": "mild", "text": "Mild (1-3 out of 10)", "clinical_significance": "Low intensity pain"},
                    {"value": "moderate", "text": "Moderate (4-6 out of 10)", "clinical_significance": "Moderate pain affecting daily activities"},
                    {"value": "severe", "text": "Severe (7-8 out of 10)", "clinical_significance": "High intensity pain requiring attention"},
                    {"value": "extreme", "text": "Extreme (9-10 out of 10)", "clinical_significance": "Severe pain requiring immediate care"}
                ]
            })
        elif 'fever' in label['label'].lower():
            questions.append({
                "question": "How long have you had fever symptoms?",
                "purpose": "Determine fever duration for diagnosis",
                "category": "symptom_analysis",
                "options": [
                    {"value": "hours", "text": "A few hours", "clinical_significance": "Acute onset fever"},
                    {"value": "1-2days", "text": "1-2 days", "clinical_significance": "Recent onset fever"},
                    {"value": "3-7days", "text": "3-7 days", "clinical_significance": "Ongoing fever requiring evaluation"},
                    {"value": "week_plus", "text": "More than a week", "clinical_significance": "Prolonged fever needs investigation"}
                ]
            })
        else:
            questions.append({
                "question": f"How often do you experience {label['label'].lower()}?",
                "purpose": "Assess symptom frequency",
                "category": "symptom_analysis",
                "options": [
                    {"value": "constant", "text": "Constantly", "clinical_significance": "Persistent symptom"},
                    {"value": "frequent", "text": "Several times a day", "clinical_significance": "Frequent occurrence"},
                    {"value": "occasional", "text": "Occasionally", "clinical_significance": "Intermittent symptom"},
                    {"value": "rare", "text": "Rarely", "clinical_significance": "Infrequent occurrence"}
                ]
            })
    
    return {
        "complaint_labels": basic_labels,
        "features_for_labels": [
            {
                "label": label["label"],
                "features": [
                    {
                        "feature": "Presence",
                        "value": "Present",
                        "clinical_relevance": "Patient reports this symptom"
                    },
                    {
                        "feature": "Severity",
                        "value": "To be determined",
                        "clinical_relevance": "Severity assessment needed"
                    }
                ]
            } for label in basic_labels
        ],
        "feature_label_matrix": [
            {
                "feature": "Patient-reported symptoms",
                "associated_labels": [label["label"] for label in basic_labels],
                "strength": "moderate",
                "diagnostic_value": "Self-reported symptoms provide initial assessment direction"
            }
        ],
        "correlated_labels": [
            {
                "primary_label": basic_labels[0]["label"] if basic_labels else "General symptoms",
                "correlated_label": basic_labels[1]["label"] if len(basic_labels) > 1 else "Associated symptoms",
                "correlation_type": "commonly_associated",
                "clinical_significance": "Symptoms often present together in various conditions",
                "example": "Multiple symptoms may indicate systemic condition requiring evaluation"
            }
        ],
        "correlated_questions": questions,
        "medical_imaging_recommendations": [
            {
                "imaging_type": "Blood test",
                "reason": "Basic laboratory workup for symptom evaluation",
                "urgency": "routine",
                "uploadable": True,
                "target_labels": [label["label"] for label in basic_labels]
            },
            {
                "imaging_type": "X-ray",
                "reason": "Imaging if physical symptoms suggest structural issues",
                "urgency": "routine",
                "uploadable": True,
                "target_labels": [label["label"] for label in basic_labels if 'pain' in label["label"].lower()]
            }
        ]
    }

def generate_fallback_icd_diagnosis(patient_data):
    """Generate fallback ICD diagnosis when GPT-4 fails"""
    
    # Get basic patient info for diagnosis context
    registration = patient_data.get('registration', {})
    age = registration.get('calculated_age') or registration.get('age', 'Unknown')
    gender = registration.get('gender', 'Unknown')
    vitals = patient_data.get('vitals', {})
    complaints = patient_data.get('complaints', {})
    
    # Basic ICD codes based on common presentations
    fallback_diagnoses = [
        {
            "rank": 1,
            "icd_code": "Z00.00",
            "disease_name": "Encounter for general adult medical examination without abnormal findings",
            "common_name": "General health checkup",
            "confidence_percentage": 70,
            "evidence_score": "MEDIUM",
            "supporting_data": ["Patient presenting for medical assessment"],
            "icd_category": "General Medical",
            "clinical_reasoning": "Default diagnosis for general medical evaluation without specific abnormal findings"
        },
        {
            "rank": 2,
            "icd_code": "R50.9",
            "disease_name": "Fever, unspecified",
            "common_name": "Fever of unknown origin",
            "confidence_percentage": 50,
            "evidence_score": "LOW",
            "supporting_data": ["General symptom assessment"],
            "icd_category": "Symptoms and Signs",
            "clinical_reasoning": "Common presenting symptom requiring evaluation"
        },
        {
            "rank": 3,
            "icd_code": "R06.02",
            "disease_name": "Shortness of breath",
            "common_name": "Difficulty breathing",
            "confidence_percentage": 45,
            "evidence_score": "LOW",
            "supporting_data": ["Respiratory symptom evaluation"],
            "icd_category": "Respiratory",
            "clinical_reasoning": "Common respiratory complaint"
        }
    ]
    
    # Adjust based on actual patient data if available
    if complaints.get('raw_text'):
        complaint_text = complaints['raw_text'].lower()
        if 'pain' in complaint_text:
            fallback_diagnoses.insert(1, {
                "rank": 2,
                "icd_code": "R52",
                "disease_name": "Pain, unspecified",
                "common_name": "General pain",
                "confidence_percentage": 60,
                "evidence_score": "MEDIUM",
                "supporting_data": ["Patient reports pain symptoms"],
                "icd_category": "Symptoms and Signs",
                "clinical_reasoning": "Patient-reported pain requiring evaluation"
            })
    
    return {
        "icd_diagnoses": fallback_diagnoses[:10],  # Max 10 diagnoses
        "primary_icd": {
            "icd_code": fallback_diagnoses[0]["icd_code"],
            "disease_name": fallback_diagnoses[0]["disease_name"],
            "confidence": f"{fallback_diagnoses[0]['confidence_percentage']}%",
            "rationale": "Most appropriate diagnosis based on available information"
        },
        "system_analysis": {
            "total_data_points": "Limited data available for analysis",
            "key_indicators": ["Basic patient presentation", "General medical assessment"],
            "excluded_codes": ["Specific disease codes pending additional evaluation"],
            "diagnostic_certainty": "Low - requires additional clinical assessment"
        },
        "icd_coding_notes": {
            "coding_methodology": "Conservative approach using general diagnostic codes",
            "differential_approach": "Broad differential pending additional information",
            "limitations": "Limited patient data available for specific diagnosis"
        }
    }

# Routes
@app.route('/')
def home():
    initialize_session()
    return render_template('index.html')

# Session management routes
@app.route('/get_session_info')
def get_session_info():
    initialize_session()
    patient_data = session.get('patient_data', {})
    return jsonify({
        'success': True,
        'step_completed': patient_data.get('step_completed', 0),
        'session_id': patient_data.get('session_id', '')
    })

@app.route('/clear_session', methods=['POST'])
def clear_session():
    session.clear()
    return jsonify({'success': True, 'message': 'Session cleared successfully'})

# Step 1: Case Category Selection
@app.route('/step1')
def step1():
    initialize_session()
    return render_template('step1.html')

@app.route('/save_case_category', methods=['POST'])
def save_case_category():
    try:
        print("Starting save_case_category")
        initialize_session()
        
        # Get request data
        data = request.get_json()
        case_category = data.get('case_category')
        case_description = data.get('case_description', '')
        
        if not case_category or case_category not in ['accident', 'illness']:
            return jsonify({'success': False, 'error': 'Invalid case category selected'})
        
        # Load or initialize patient data using file storage
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        # Define Step 1 action fields that need "-A" suffix
        step1_action_fields = {
            'full_name': 'A',
            'address': 'A',
            'phone': 'A',
            'email': 'A',
            'insurance_doc': 'A',
            'marital_status': 'A',
            'emergency_name': 'A',
            'emergency_relation': 'A',
            'emergency_phone': 'A',
            'education_level': 'A',
            'employment_status': 'A',
            'economic_status': 'A',
            'income_source': 'A',
            'family_history': 'A',
            'vaccine_doc': 'A',
            'health_card': 'A',
            'blood_group': 'A'
        }
        
        # Define Step 1 outcome fields that need "-O" suffix
        step1_outcome_fields = {
            'date_of_birth': 'O',
            'gender': 'O', 
            'diabetes': 'O',
            'hypertension': 'O',
            'asthma': 'O',
            'heart_disease': 'O',
            'lab_reports': 'O',
            'medical_images': 'O',
            'signaling_reports': 'O',
            'currently_pregnant': 'O',
            'pregnancy_month': 'O',
            'recent_childbirth': 'O'
        }
        
        # Function to append appropriate suffix to field values
        def process_field_value(field_name, field_value):
            if not field_value:
                return field_value
                
            str_value = str(field_value)
            
            # Process action fields with "-A" suffix
            if field_name in step1_action_fields:
                if not str_value.endswith('-A'):
                    return f"{str_value}-A"
                return str_value
            
            # Process outcome fields with "-O" suffix
            elif field_name in step1_outcome_fields:
                if not str_value.endswith('-O'):
                    return f"{str_value}-O"
                return str_value
            
            return field_value
        
        # Process any existing fields from registration data if available
        if 'registration' in patient_data:
            registration = patient_data['registration']
            
            # Process action fields and append "-A"
            for field_name in step1_action_fields:
                if field_name in registration:
                    original_value = registration[field_name]
                    processed_value = process_field_value(field_name, original_value)
                    registration[field_name] = processed_value
                    print(f"Processed action field {field_name}: '{original_value}' -> '{processed_value}'")
            
            # Process outcome fields and append "-O"
            for field_name in step1_outcome_fields:
                if field_name in registration:
                    original_value = registration[field_name]
                    processed_value = process_field_value(field_name, original_value)
                    registration[field_name] = processed_value
                    print(f"Processed outcome field {field_name}: '{original_value}' -> '{processed_value}'")
        
        # Store case category data
        case_data = {
            'case_category': case_category,
            'case_description': case_description,
            'completed_at': datetime.now().isoformat()
        }
        
        patient_data['case_category'] = case_data
        patient_data['step_completed'] = 1
        
        # Add field processing metadata
        patient_data['field_processing'] = {
            'step1_action_fields_processed': True,
            'step1_outcome_fields_processed': True,
            'processed_at': datetime.now().isoformat(),
            'action_fields_list': list(step1_action_fields.keys()),
            'outcome_fields_list': list(step1_outcome_fields.keys())
        }
        
        # Save to file
        if save_patient_data(patient_data):
            print(f"Case category saved successfully: {case_category}")
            print(f"Outcome fields processing completed for Step 1")
        else:
            print("ERROR: Failed to save case category to file")
            return jsonify({'success': False, 'error': 'Failed to save case category data'})
        
        # Update data timestamp for this step
        update_data_timestamp(1)
        
        # Keep minimal data in session
        if 'patient_data' not in session:
            session['patient_data'] = {}
        session['patient_data']['step_completed'] = 1
        session.modified = True
        
        return jsonify({'success': True, 'message': 'Case category saved successfully'})
        
    except Exception as e:
        print(f"Error in save_case_category: {str(e)}")
        return jsonify({'success': False, 'error': f'Failed to save case category: {str(e)}'})

def invalidate_downstream_steps(from_step):
    """Clear data from downstream steps when earlier step is modified"""
    try:
        patient_data = session.get('patient_data', {})
        
        if from_step <= 1:
            # Clear all downstream data from step 2 onwards
            patient_data['registration'] = {}
            patient_data['vitals'] = {}
            patient_data['follow_up_questions'] = {}
            patient_data['complaints'] = {}
            patient_data['complaint_analysis'] = {}
            patient_data['diagnosis'] = {}
        elif from_step <= 2:
            # Clear from step 3 onwards
            patient_data['vitals'] = {}
            patient_data['follow_up_questions'] = {}
            patient_data['complaints'] = {}
            patient_data['complaint_analysis'] = {}
            patient_data['diagnosis'] = {}
        elif from_step <= 3:
            # Clear from step 4 onwards
            patient_data['follow_up_questions'] = {}
            patient_data['complaints'] = {}
            patient_data['complaint_analysis'] = {}
            patient_data['diagnosis'] = {}
        elif from_step <= 4:
            # Clear from step 5 onwards
            patient_data['complaints'] = {}
            patient_data['complaint_analysis'] = {}
            patient_data['diagnosis'] = {}
        elif from_step <= 5:
            # Clear from step 6 onwards
            patient_data['complaint_analysis'] = {}
            patient_data['diagnosis'] = {}
        elif from_step <= 6:
            # Clear diagnosis only
            patient_data['diagnosis'] = {}
        
        # Reset step completed to current step
        patient_data['step_completed'] = from_step
        session.modified = True
        print(f"Invalidated downstream steps from step {from_step}")
    except Exception as e:
        print(f"Error invalidating downstream steps from step {from_step}: {str(e)}")

# Step 2: Patient Registration
@app.route('/step2')
def step2():
    if not validate_session_step(1):
        return redirect('/')
    return render_template('step2.html')

# Global mapping for Action (A) and Outcome (O) categories for Step 2
STEP2_FIELD_CATEGORIES = {
    # Action fields (for documentation and doctor identification)
    'full_name': 'A',
    'address': 'A',
    'phone': 'A',
    'email': 'A',
    'language': 'A',
    'emergency_name': 'A',
    'emergency_relation': 'A',
    'emergency_phone': 'A',
    'marital_status': 'A',
    'education_level': 'A',
    'employment_status': 'A',
    'economic_status': 'A',
    'income_source': 'A',
    'family_history': 'A',
    'emr_existing': 'A',
    'emr_register': 'A',
    'insurance_doc': 'A',
    'vaccine_doc': 'A',
    'health_card': 'A',
    'aadhar_front': 'A',
    'aadhar_back': 'A',
    'aadhar_combined': 'A',
    
    # Outcome fields (required for diagnosis)
    'date_of_birth': 'O',  # For age calculation
    'calculated_age': 'O',
    'gender': 'O',
    'occupation': 'O',
    'occupation_detail': 'O',
    'diabetes': 'O',
    'hypertension': 'O',
    'asthma': 'O',
    'heart_disease': 'O'
}

def categorize_step2_data(form_data):
    """Categorize Step 2 data into Action and Outcome categories"""
    action_data = {}
    outcome_data = {}
    
    for field_name, value in form_data.items():
        category = STEP2_FIELD_CATEGORIES.get(field_name, 'A')  # Default to Action
        
        if category == 'A':
            action_data[field_name] = value
        else:
            outcome_data[field_name] = value
    
    return action_data, outcome_data

@app.route('/save_registration', methods=['POST'])
def save_registration():
    try:
        print("Starting save_registration")
        initialize_session()
        
        # Validate that Step 1 (case category) is completed
        if not validate_session_step(1):
            return jsonify({'success': False, 'error': 'Please complete case category selection first'})
        
        # Check if this is a modification of existing data using file storage
        patient_data = load_patient_data()
        existing_registration = patient_data.get('registration', {}) if patient_data else {}
        is_modification = bool(existing_registration)
        
        # Define action fields that need "-A" suffix
        action_fields_with_suffix = {
            'full_name': 'A',
            'address': 'A',
            'phone': 'A',
            'email': 'A',
            'insurance_doc': 'A',
            'marital_status': 'A',
            'emergency_name': 'A',
            'emergency_relation': 'A',
            'emergency_phone': 'A',
            'education_level': 'A',
            'employment_status': 'A',
            'economic_status': 'A',
            'income_source': 'A',
            'family_history': 'A',
            'vaccine_doc': 'A',
            'health_card': 'A',
            'blood_group': 'A',
            'language': 'A',
            'emr_existing': 'A',
            'emr_register': 'A',
            'aadhar_front': 'A',
            'aadhar_back': 'A',
            'aadhar_combined': 'A'
        }
        
        # Define outcome fields that need "-O" suffix
        outcome_fields_with_suffix = {
            'date_of_birth': 'O',
            'gender': 'O', 
            'diabetes': 'O',
            'hypertension': 'O',
            'asthma': 'O',
            'heart_disease': 'O',
            'lab_reports': 'O',
            'medical_images': 'O',
            'signaling_reports': 'O',
            'currently_pregnant': 'O',
            'pregnancy_month': 'O',
            'recent_childbirth': 'O',
            'calculated_age': 'O',
            'occupation': 'O',
            'occupation_detail': 'O'
        }
        
        # Function to process fields with appropriate suffix
        def process_field_value(field_name, field_value):
            if not field_value:
                return field_value
                
            str_value = str(field_value)
            
            # Process action fields with "-A" suffix
            if field_name in action_fields_with_suffix:
                if not str_value.endswith('-A'):
                    return f"{str_value}-A"
                return str_value
            
            # Process outcome fields with "-O" suffix
            elif field_name in outcome_fields_with_suffix:
                if not str_value.endswith('-O'):
                    return f"{str_value}-O"
                return str_value
            
            return field_value
        
        # Collect all form data including new fields
        registration_data = {}
        
        # Handle regular form fields
        form_fields = [
            'full_name', 'date_of_birth', 'gender', 'address', 'phone', 'email',
            'language', 'emergency_name', 'emergency_relation', 'emergency_phone',
            'occupation', 'occupation_detail', 'marital_status', 'education_level',
            'employment_status', 'economic_status', 'income_source',
            'diabetes', 'hypertension', 'asthma', 'heart_disease', 'family_history',
            'calculated_age',
            # New medical reports fields
            'lab_reports', 'medical_images', 'signaling_reports',
            # New EMR fields
            'emr_existing', 'emr_register',
            # Female-specific fields
            'currently_pregnant', 'pregnancy_month', 'recent_childbirth'
        ]
        
        for field in form_fields:
            value = request.form.get(field, '')
            if value:  # Only store non-empty values
                # Process fields with appropriate suffix
                processed_value = process_field_value(field, value)
                registration_data[field] = processed_value
                
                # Log the processing for action and outcome fields
                if field in action_fields_with_suffix:
                    print(f"Processed action field {field}: '{value}' -> '{processed_value}'")
                elif field in outcome_fields_with_suffix:
                    print(f"Processed outcome field {field}: '{value}' -> '{processed_value}'")
        
        # Handle file uploads
        file_fields = ['aadhar_front', 'aadhar_back', 'aadhar_combined', 'insurance_doc', 'vaccine_doc', 'health_card']
        for field in file_fields:
            if field in request.files:
                file = request.files[field]
                if file and file.filename:
                    # Process file field with appropriate suffix
                    processed_filename = process_field_value(field, file.filename)
                    registration_data[field] = processed_filename
                    print(f"File uploaded for {field}: {file.filename} -> {processed_filename}")
        
        # Categorize data into Action and Outcome
        action_data, outcome_data = categorize_step2_data(registration_data)
        
        # Store both categorized and complete data
        registration_data['action_data'] = action_data
        registration_data['outcome_data'] = outcome_data
        registration_data['completed_at'] = datetime.now().isoformat()
        registration_data['action_fields_processed'] = True
        registration_data['outcome_fields_processed'] = True
        registration_data['processed_action_fields'] = list(action_fields_with_suffix.keys())
        registration_data['processed_outcome_fields'] = list(outcome_fields_with_suffix.keys())
        
        print(f"Registration data collected: {len(registration_data)} total fields")
        print(f"Action data fields: {len(action_data)}")
        print(f"Outcome data fields: {len(outcome_data)}")
        print(f"Action fields with '-A' suffix: {len([f for f in registration_data.keys() if f in action_fields_with_suffix])}")
        print(f"Outcome fields with '-O' suffix: {len([f for f in registration_data.keys() if f in outcome_fields_with_suffix])}")
        
        # Use file storage instead of session
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        patient_data['registration'] = registration_data
        patient_data['step_completed'] = 2
        
        # Save to file
        if save_patient_data(patient_data):
            print("Registration saved successfully to file")
        else:
            print("ERROR: Failed to save registration to file")
            return jsonify({'success': False, 'error': 'Failed to save registration data'})
        
        # Update data timestamp for this step
        update_data_timestamp(2)
        
        # If this is a modification, invalidate downstream steps
        if is_modification:
            invalidate_downstream_steps(2)
        
        # Keep minimal data in session
        if 'patient_data' not in session:
            session['patient_data'] = {}
        session['patient_data']['step_completed'] = 2
        session.modified = True
        
        print("Registration saved successfully")
        return jsonify({
            'success': True, 
            'message': 'Registration completed successfully',
            'action_fields': len(action_data),
            'outcome_fields': len(outcome_data),
            'processed_action_fields': len([f for f in registration_data.keys() if f in action_fields_with_suffix]),
            'processed_outcome_fields': len([f for f in registration_data.keys() if f in outcome_fields_with_suffix])
        })
        
    except Exception as e:
        print(f"Error in save_registration: {str(e)}")
        return jsonify({'success': False, 'error': f'Failed to save registration: {str(e)}'})

# Helper function to get diagnosis-relevant data from Step 1
def get_step1_diagnosis_data():
    """Extract only diagnosis-relevant (Outcome) data from Step 1"""
    if 'patient_data' not in session or 'registration' not in session['patient_data']:
        return {}
    
    registration = session['patient_data']['registration']
    return registration.get('outcome_data', {})

@app.route('/analyze_emr', methods=['POST'])
def analyze_emr():
    """Analyze uploaded EMR document using LLM"""
    try:
        if 'emr_file' not in request.files:
            return jsonify({'success': False, 'error': 'No EMR file uploaded'})
        
        file = request.files['emr_file']
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'})
        
        # Read file content
        file_content = file.read()
        file_type = file.content_type
        
        # Encode file content for API
        if file_type.startswith('image/'):
            # For images, use base64 encoding
            encoded_content = base64.b64encode(file_content).decode('utf-8')
            content_type = "image"
        elif file_type == 'application/pdf':
            # For PDFs, use base64 encoding (OpenAI can handle PDF analysis)
            encoded_content = base64.b64encode(file_content).decode('utf-8')
            content_type = "pdf"
        else:
            return jsonify({'success': False, 'error': 'Unsupported file type'})
        
        # Prepare LLM prompt for EMR analysis
        prompt = f"""
        Analyze the uploaded Electronic Medical Record (EMR) document and provide a concise medical insights summary.

        ANALYSIS REQUIREMENTS:
        1. Extract key medical information including:
           - Patient demographics mentioned
           - Medical conditions/diagnoses
           - Medications and treatments
           - Test results and values
           - Allergies and contraindications
           - Previous procedures or surgeries
           - Current symptoms or concerns
           
        2. Provide insights in a structured format:
           - Critical findings that require immediate attention
           - Chronic conditions requiring ongoing management
           - Recent changes in health status
           - Important medication information
           - Relevant allergies or contraindications
           
        3. Keep the summary concise (3-5 bullet points) but medically relevant
        4. Highlight any red flags or concerning findings
        5. Focus on information relevant to current care decisions

        RESPONSE FORMAT:
        Provide a brief, professional medical summary that would be useful for a healthcare provider making current diagnostic decisions.
        Use clear, concise language with medical terminology where appropriate.
        """

        # Make API call to OpenAI
        response = openai_client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "system", 
                    "content": "You are a medical AI assistant specialized in analyzing Electronic Medical Records (EMR). Provide accurate, concise medical insights from uploaded documents."
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url" if content_type == "image" else "text",
                            "image_url": {
                                "url": f"data:{file_type};base64,{encoded_content}"
                            } if content_type == "image" else {"text": f"PDF Content (Base64): {encoded_content[:1000]}..."}
                        }
                    ]
                }
            ],
            max_tokens=500,
            temperature=0.3
        )
        
        insights = response.choices[0].message.content.strip()
        
        # Store abbreviated EMR insights to reduce session size
        if 'patient_data' not in session:
            session['patient_data'] = {}
        if 'registration' not in session['patient_data']:
            session['patient_data']['registration'] = {}
        
        # Store only abbreviated insights to avoid session size issues
        abbreviated_insights = insights[:300] + "..." if len(insights) > 300 else insights
        session['patient_data']['registration']['emr_insights'] = abbreviated_insights
        
        return jsonify({
            'success': True,
            'insights': insights
        })
        
    except Exception as e:
        print(f"EMR analysis error: {str(e)}")
        return jsonify({
            'success': False,
            'error': f'Error analyzing EMR: {str(e)}'
        })

@app.route('/process_aadhaar', methods=['POST'])
def process_aadhaar():
    """Process uploaded Aadhaar card image and extract data using LLM"""
    try:
        if 'aadhaar_image' not in request.files:
            return jsonify({'success': False, 'error': 'No Aadhaar image uploaded'})
        
        file = request.files['aadhaar_image']
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'})
        
        # Read file content
        file_content = file.read()
        file_type = file.content_type
        
        # Validate file type (only images)
        if not file_type.startswith('image/'):
            return jsonify({'success': False, 'error': 'Please upload a valid image file (JPG, PNG, etc.)'})
        
        # Encode image content for API
        encoded_content = base64.b64encode(file_content).decode('utf-8')
        
        # Prepare LLM prompt for Aadhaar analysis
        prompt = """
        Analyze the uploaded Aadhaar card image and extract personal information.

        EXTRACTION REQUIREMENTS:
        1. Extract all visible text and personal details from the Aadhaar card
        2. Identify and extract the following fields if visible:
           - Full Name
           - Date of Birth (in DD/MM/YYYY or DD-MM-YYYY format)
           - Gender (Male/Female)
           - Address (complete address)
           - Aadhaar Number (12-digit number)
           
        3. Handle both front and back sides of Aadhaar card
        4. If the image contains both sides, extract information from both
        5. Clean and format the extracted data appropriately
        
        IMPORTANT INSTRUCTIONS:
        - Extract ONLY what is clearly visible and readable
        - Do not guess or infer information that is not clearly visible
        - For dates, convert to standard format DD/MM/YYYY
        - For gender, use exact text (Male/Female) as shown on card
        - For addresses, extract the complete address as shown
        - If any field is not visible or unclear, mark it as null
        
        RESPONSE FORMAT (JSON):
        {
            "success": true,
            "extracted_data": {
                "full_name": "Complete name as on Aadhaar",
                "date_of_birth": "DD/MM/YYYY format",
                "gender": "Male/Female",
                "address": "Complete address as on card",
                "aadhaar_number": "12-digit number if visible",
                "extraction_confidence": "high/medium/low",
                "extracted_from": "Description of what was processed (front/back/both sides)"
            }
        }
        
        If extraction fails or image is unclear, return:
        {
            "success": false,
            "error": "Clear description of the issue"
        }
        """

        # Make API call to OpenAI for Aadhaar analysis
        response = openai_client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "system", 
                    "content": "You are an expert document analysis AI specialized in extracting information from Indian Aadhaar cards. You can read text from images with high accuracy and extract personal information reliably."
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{file_type};base64,{encoded_content}"
                            }
                        }
                    ]
                }
            ],
            max_tokens=800,
            temperature=0.1  # Low temperature for more accurate extraction
        )
        
        result = response.choices[0].message.content.strip()
        
        # Parse the JSON response
        if result.startswith('```json'):
            result = result[7:-3]
        elif result.startswith('```'):
            result = result[3:-3]
        
        result = result.strip()
        
        try:
            # Extract JSON from response
            json_start = result.find('{')
            json_end = result.rfind('}') + 1
            
            if json_start == -1 or json_end == 0:
                raise Exception("No valid JSON found in response")
            
            json_content = result[json_start:json_end]
            extraction_result = json.loads(json_content)
            
            if extraction_result.get('success'):
                # Store Aadhaar data in session
                if 'patient_data' not in session:
                    session['patient_data'] = {}
                if 'registration' not in session['patient_data']:
                    session['patient_data']['registration'] = {}
                
                session['patient_data']['registration']['aadhaar_extraction'] = extraction_result['extracted_data']
                session.modified = True
                
                return jsonify(extraction_result)
            else:
                return jsonify({
                    'success': False,
                    'error': extraction_result.get('error', 'Failed to extract data from Aadhaar card')
                })
                
        except json.JSONDecodeError as e:
            print(f"JSON parsing error in Aadhaar extraction: {str(e)}")
            return jsonify({
                'success': False,
                'error': 'Failed to parse extraction results. Please try with a clearer image.'
            })
        
    except Exception as e:
        print(f"Aadhaar processing error: {str(e)}")
        return jsonify({
            'success': False,
            'error': f'Error processing Aadhaar card: {str(e)}'
        })

@app.route('/analyze_medical_photo', methods=['POST'])
def analyze_medical_photo():
    """Analyze uploaded medical photos (tongue, throat, skin/infection) using LLM"""
    try:
        if 'image' not in request.files:
            return jsonify({'success': False, 'error': 'No image uploaded'})
        
        file = request.files['image']
        photo_type = request.form.get('photo_type', 'unknown')
        category = request.form.get('category', photo_type)  # Support Step 3 categories
        report_type = request.form.get('report_type', '')   # Support Step 3 report types
        
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'})
        
        # Read and encode file content
        file_content = file.read()
        file_type = file.content_type
        
        # Validate file type (only images)
        if not file_type.startswith('image/'):
            return jsonify({'success': False, 'error': 'Please upload a valid image file'})
        
        # Encode image content for API
        encoded_content = base64.b64encode(file_content).decode('utf-8')
        
        # Create specialized prompts based on photo type
        prompts = {
            'tongue': """
            Analyze this tongue photograph for medical assessment. Provide detailed insights about:
            
            TONGUE ANALYSIS FOCUS:
            1. Color and texture (pink, red, pale, coated, smooth, etc.)
            2. Coating presence and characteristics (white, yellow, thick, thin, etc.)
            3. Size and shape abnormalities
            4. Lesions, spots, or unusual markings
            5. Signs of dehydration, infection, or nutritional deficiencies
            6. Tongue mobility and position
            7. Any visible inflammation or swelling
            
            MEDICAL CONTEXT:
            - Tongue appearance can indicate systemic health conditions
            - Look for signs of oral thrush, geographic tongue, or other conditions
            - Consider hydration status and nutritional indicators
            """,
            
            'throat': """
            Analyze this throat/oral cavity photograph for medical assessment. Provide detailed insights about:
            
            THROAT ANALYSIS FOCUS:
            1. Throat color and appearance (normal pink, red, inflamed, etc.)
            2. Tonsil condition (size, color, presence of exudate or spots)
            3. Pharyngeal wall appearance
            4. Presence of swelling, inflammation, or infection signs
            5. White patches, pus, or unusual discharge
            6. Uvula position and appearance
            7. Overall oral cavity health
            
            MEDICAL CONTEXT:
            - Look for signs of strep throat, viral infections, or bacterial infections
            - Assess for tonsillitis, pharyngitis, or other throat conditions
            - Note any concerning features requiring medical attention
            """,
            
            'infection': """
            Analyze this skin condition/infection photograph for medical assessment. Provide detailed insights about:
            
            SKIN ANALYSIS FOCUS:
            1. Type of skin lesion or condition (rash, infection, wound, etc.)
            2. Color characteristics (red, pink, brown, black, white, etc.)
            3. Texture and surface appearance (smooth, rough, scaly, bumpy, etc.)
            4. Size, shape, and distribution pattern
            5. Signs of infection (pus, discharge, heat, swelling)
            6. Healing status or progression indicators
            7. Potential causes or underlying conditions
            
            MEDICAL CONTEXT:
            - Identify possible skin conditions (eczema, dermatitis, infections, etc.)
            - Assess severity and urgency level
            - Look for signs requiring immediate medical attention
            """,
            
            # Step 3 categories
            'laboratory': f"""
            Analyze this laboratory test report image for medical assessment. Provide detailed insights about:
            
            LABORATORY ANALYSIS FOCUS:
            1. All visible test names and values
            2. Reference ranges for each test
            3. Which values are within/outside normal ranges
            4. Clinical significance of abnormal results
            5. Potential health implications
            6. Patterns suggesting specific conditions
            7. Critical values requiring immediate attention
            
            MEDICAL CONTEXT:
            - Extract all numerical values and test names accurately
            - Identify concerning patterns in lab results
            - Consider relationships between different test values
            - Note any critical or panic values
            """,
            
            'medical_image': f"""
            Analyze this medical imaging study for medical assessment. Provide detailed insights about:
            
            IMAGING TYPE: {report_type.upper() if report_type else 'UNKNOWN'}
            
            MEDICAL IMAGING ANALYSIS FOCUS:
            1. Type of imaging study confirmed
            2. Anatomical structures visible
            3. Normal findings and structures
            4. Abnormal findings or pathology
            5. Technical quality of the image
            6. Clinical interpretation of findings
            7. Recommendations for follow-up
            
            MEDICAL CONTEXT:
            - Identify the specific type of imaging (X-ray, CT, MRI, ultrasound, etc.)
            - Describe anatomical landmarks and structures
            - Note any pathological changes or abnormalities
            - Assess image quality and diagnostic value
            """,
            
            'signal': f"""
            Analyze this signal/trace report for medical assessment. Provide detailed insights about:
            
            SIGNAL TYPE: {report_type.upper() if report_type else 'UNKNOWN'}
            
            SIGNAL ANALYSIS FOCUS:
            1. Type of signal study confirmed (ECG, EEG, EMG, etc.)
            2. Rhythm and pattern analysis
            3. Wave morphology and characteristics
            4. Timing intervals and measurements
            5. Normal vs abnormal patterns
            6. Clinical significance of findings
            7. Urgency level of any abnormalities
            
            MEDICAL CONTEXT:
            - Interpret waveforms and signal patterns
            - Identify arrhythmias, abnormal rhythms, or signal disturbances
            - Assess for signs requiring immediate medical attention
            - Consider clinical correlation with patient symptoms
            """
        }
        
        # Determine which prompt to use
        if category in ['laboratory', 'medical_image', 'signal']:
            base_prompt = prompts[category]
        else:
            base_prompt = prompts.get(photo_type, prompts['infection'])
        
        full_prompt = f"""
        {base_prompt}
        
        RESPONSE FORMAT (JSON):
        {{
            "success": true,
            "insights": {{
                "general_findings": "Overall description of what is observed",
                "specific_observations": ["List of specific medical observations"],
                "confidence_level": "High/Medium/Low",
                "recommendations": "Medical recommendations and next steps",
                "concerns": ["List any concerning findings requiring attention"],
                "normal_features": ["List normal/healthy features observed"],
                "follow_up_needed": "Yes/No with explanation"
            }}
        }}
        
        IMPORTANT:
        - Provide medical observations only, not definitive diagnoses
        - Use professional medical terminology
        - Be specific about visual characteristics
        - Indicate confidence level in observations
        - Highlight any concerning features
        - Suggest appropriate medical follow-up when needed
        """

        # Make API call to OpenAI for medical photo analysis
        response = openai_client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "system", 
                    "content": "You are a medical AI assistant specialized in analyzing medical photographs. Provide accurate, professional medical observations while emphasizing that these are visual assessments only and not substitutes for professional medical diagnosis."
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": full_prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{file_type};base64,{encoded_content}"
                            }
                        }
                    ]
                }
            ],
            max_tokens=1000,
            temperature=0.3  # Lower temperature for more consistent medical analysis
        )
        
        result = response.choices[0].message.content.strip()
        
        # Parse the JSON response
        if result.startswith('```json'):
            result = result[7:-3]
        elif result.startswith('```'):
            result = result[3:-3]
        
        result = result.strip()
        
        try:
            # Extract JSON from response
            json_start = result.find('{')
            json_end = result.rfind('}') + 1
            
            if json_start == -1 or json_end == 0:
                raise Exception("No valid JSON found in response")
            
            json_content = result[json_start:json_end]
            analysis_result = json.loads(json_content)
            
            if analysis_result.get('success'):
                # Store medical photo analysis in session
                if 'patient_data' not in session:
                    session['patient_data'] = {}
                
                # Handle Step 3 categories differently from Step 2
                if category in ['laboratory', 'medical_image', 'signal']:
                    # Step 3: Store minimal data to avoid session size issues
                    if 'medical_reports_analysis' not in session['patient_data']:
                        session['patient_data']['medical_reports_analysis'] = []
                    
                    # Store only essential metadata, not full analysis to reduce session size
                    session['patient_data']['medical_reports_analysis'].append({
                        'file_name': file.filename,
                        'category': category,
                        'report_type': report_type,
                        'analyzed': True,  # Just track that it was analyzed
                        'analyzed_at': datetime.now().isoformat()
                    })
                else:
                    # Step 2: Store abbreviated vitals analysis
                    if 'vitals' not in session['patient_data']:
                        session['patient_data']['vitals'] = {}
                    # Store only key points, not full analysis
                    insights = analysis_result['insights']
                    abbreviated_insights = insights[:200] + "..." if len(insights) > 200 else insights
                    session['patient_data']['vitals'][f'{photo_type}_photo_analysis'] = abbreviated_insights
                
                session.modified = True
                
                return jsonify(analysis_result)
            else:
                return jsonify({
                    'success': False,
                    'error': analysis_result.get('error', 'Failed to analyze medical photo')
                })
                
        except json.JSONDecodeError as e:
            print(f"JSON parsing error in medical photo analysis: {str(e)}")
            return jsonify({
                'success': False,
                'error': 'Failed to parse analysis results. Please try with a clearer image.'
            })
        
    except Exception as e:
        print(f"Medical photo analysis error: {str(e)}")
        return jsonify({
            'success': False,
            'error': f'Error analyzing medical photo: {str(e)}'
        })

# Step 3: Vital Signs
@app.route('/step3')
def step3():
    if not validate_session_step(2):
        return redirect('/')
    return render_template('step3.html')

@app.route('/save_vitals', methods=['POST'])
def save_vitals():
    try:
        if not validate_session_step(2):
            return jsonify({'success': False, 'error': 'Please complete registration first'})
        
        # Check if this is a modification of existing data using file storage
        patient_data = load_patient_data()
        existing_vitals = patient_data.get('vitals', {}) if patient_data else {}
        is_modification = bool(existing_vitals)
        
        # Core vital signs
        vitals_data = {
            # Temperature
            'temperature': request.form.get('temperature'),
            'temperature_unit': request.form.get('temperature_unit', 'celsius'),
            
            # Cardiovascular
            'pulse_rate': request.form.get('pulse_rate'),
            'respiratory_rate': request.form.get('respiratory_rate'),
            'systolic_bp': request.form.get('systolic_bp'),
            'diastolic_bp': request.form.get('diastolic_bp'),
            'oxygen_saturation': request.form.get('oxygen_saturation'),
            
            # Body Mass Composition
            'body_fat_percentage': request.form.get('body_fat_percentage'),
            'fat_mass': request.form.get('fat_mass'),
            'lean_body_mass': request.form.get('lean_body_mass'),
            'muscle_mass': request.form.get('muscle_mass'),
            'bone_density': request.form.get('bone_density'),
            'total_body_water': request.form.get('total_body_water'),
            'bmi': request.form.get('bmi'),
            'segmental_analysis': request.form.get('segmental_analysis'),
            
            # Blood Glucose
            'blood_glucose': request.form.get('blood_glucose'),
            'glucose_timing': request.form.get('glucose_timing', 'random'),
            
            # Heart & Lung Assessment
            'lung_congestion': request.form.get('lung_congestion', 'none'),
            'water_in_lungs': request.form.get('water_in_lungs', 'none'),
            'heart_lung_notes': request.form.get('heart_lung_notes'),
            
            # ECG
            'ecg_available': request.form.get('ecg_available', 'no'),
            'ecg_findings': request.form.get('ecg_findings'),
            
            # Respiratory Function
            'fev1': request.form.get('fev1'),
            'pef': request.form.get('pef'),
            'respiratory_notes': request.form.get('respiratory_notes'),
            
            # Photography and Comments
            'mouth_throat_comments': request.form.get('mouth_throat_comments'),
            'throat_manual_comments': request.form.get('throat_manual_comments'),
            'infection_location': request.form.get('infection_location'),
            'skin_infection_comments': request.form.get('skin_infection_comments'),
            
            # AI Insights from photo analysis
            'tongue_ai_insights': request.form.get('tongue_ai_insights'),
            'throat_ai_insights': request.form.get('throat_ai_insights'),
            'infection_ai_insights': request.form.get('infection_ai_insights'),
            
            'completed_at': datetime.now().isoformat()
        }
        
        # Handle file uploads
        file_fields = ['tongue_photo', 'throat_photo', 'infection_photo']
        for field in file_fields:
            if field in request.files:
                file = request.files[field]
                if file and file.filename:
                    # In a real implementation, you would save the file and store the path
                    # For now, we'll just store the filename
                    vitals_data[field] = file.filename
                    print(f"Medical photo uploaded for {field}: {file.filename}")
        
        # Save to file storage instead of session
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        patient_data['vitals'] = vitals_data
        patient_data['step_completed'] = 3
        
        # Save to file
        if save_patient_data(patient_data):
            print("Vitals saved successfully to file")
        else:
            print("ERROR: Failed to save vitals to file")
            return jsonify({'success': False, 'error': 'Failed to save vitals data'})
        
        # Update data timestamp for this step
        update_data_timestamp(3)
        
        # If this is a modification, invalidate downstream steps
        if is_modification:
            invalidate_downstream_steps(3)
        
        # Keep minimal data in session
        if 'patient_data' not in session:
            session['patient_data'] = {}
        session['patient_data']['step_completed'] = 3
        session.modified = True
        
        return jsonify({'success': True, 'message': 'Comprehensive vitals saved successfully'})
        
    except Exception as e:
        print(f"Error in save_vitals: {str(e)}")
        return jsonify({'success': False, 'error': f'Failed to save vitals: {str(e)}'})

# Step 4: Medical Reports & Clinical Assessment
@app.route('/step4')
def step4():
    if not validate_session_step(3):
        return redirect('/')
    return render_template('step4.html')

@app.route('/generate_followup_questions', methods=['POST'])
def generate_followup_questions():
    if not validate_session_step(3):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    # Check if we need to regenerate LLM response
    if not needs_llm_regeneration(4):
        # Return existing questions if no regeneration needed
        patient_data = load_patient_data()
        existing_questions = patient_data.get('follow_up_questions', {}).get('questions') if patient_data else None
        if existing_questions:
            print("Using existing follow-up questions (no regeneration needed)")
            return jsonify({'success': True, 'questions': existing_questions})
    
    print("Generating new follow-up questions (regeneration needed)")
    patient_data = load_patient_data()
    if not patient_data:
        return jsonify({'success': False, 'error': 'No patient data found'})
    
    prompt = f"""
    You are a medical AI assistant analyzing patient vital signs data. Your primary focus is to identify and generate specific follow-up questions ONLY for vital signs that are outside normal ranges.

    PATIENT DATA FOR ANALYSIS:
    Registration Data: {json.dumps(patient_data.get('registration', {}), indent=2)}
    Vital Signs Data: {json.dumps(patient_data.get('vitals', {}), indent=2)}

    VITAL SIGNS NORMAL RANGES FOR STRICT ANALYSIS:
    1. BLOOD PRESSURE: Normal 90-120/60-80 mmHg (Check systolic_bp and diastolic_bp)
    2. HEART RATE/PULSE: Normal 60-100 bpm (Check pulse_rate)
    3. TEMPERATURE: Normal 97.0-99.5°F (36.1-37.5°C) (Check temperature and temperature_unit)
    4. OXYGEN SATURATION: Normal >95% (Check oxygen_saturation)
    5. BLOOD GLUCOSE: Normal fasting 70-100 mg/dL, random <140 mg/dL (Check blood_glucose and glucose_timing)
    6. BMI: Normal 18.5-24.9 (Check bmi)
    7. RESPIRATORY RATE: Normal 12-20 breaths/min (Check respiratory_rate)

    CRITICAL INSTRUCTION - ONLY GENERATE QUESTIONS FOR ABNORMAL VITAL SIGNS:
    
    STEP 1: ANALYZE EACH VITAL SIGN VALUE
    - Compare each provided vital sign value against the normal ranges above
    - Identify which specific vital signs are outside normal ranges
    - Calculate the degree of abnormality (mild, moderate, severe)
    
    STEP 2: QUESTION GENERATION RULES
    - ONLY generate questions for vital signs that are actually abnormal
    - If ALL vital signs are within normal ranges, return an empty questions array
    - For EACH abnormal vital sign, generate 2-3 specific questions about:
      * Duration and onset of the abnormal reading
      * Associated symptoms related to that specific vital sign abnormality
      * Possible triggers or causes for that specific abnormal value
      * Current medications or treatments affecting that vital sign
    
    STEP 3: NO GENERAL QUESTIONS
    - Do NOT generate general medical history questions
    - Do NOT ask about family history, lifestyle, or preventive care
    - Do NOT include questions unrelated to the specific abnormal vital signs
    - Focus EXCLUSIVELY on the out-of-range vital signs

    MANDATORY REQUIREMENTS:
    - ONLY generate questions for vital signs that are measurably outside normal ranges
    - Include the exact abnormal value and normal range in each question
    - Mark all questions as "critical" or "high" priority since they target abnormalities
    - If no vital signs are abnormal, return empty questions array with explanation

    RESPONSE FORMAT (JSON):
    {{
        "questions": [
            {{
                "id": "q1",
                "question": "Your [SPECIFIC VITAL SIGN] reading of [EXACT VALUE] is [above/below] the normal range of [NORMAL RANGE]. How long have you been experiencing this abnormal reading?",
                "category": "vitals_abnormal",
                "priority": "critical|high",
                "reasoning": "This question targets the specific abnormal vital sign to understand duration and progression",
                "abnormal_finding": "Specific vital sign name and abnormal value",
                "normal_range": "What the normal range should be for this vital sign",
                "vital_sign_affected": "Name of the specific vital sign (e.g., 'blood_pressure', 'heart_rate', etc.)"
            }}
        ],
        "vital_status": {{
            "all_normal": true/false,
            "abnormal_findings": ["List each specific abnormal vital sign with exact values and normal ranges"],
            "total_abnormal_count": 0
        }},
        "analysis_summary": "Brief explanation of which vital signs are abnormal and why questions are being generated, or explanation that all vitals are normal",
        "critical_flags": ["List any immediately concerning abnormal vital signs requiring urgent attention"]
    }}

    EXAMPLES:
    - If blood pressure is 160/90 (abnormal): "Your blood pressure reading of 160/90 mmHg is above the normal range of 90-120/60-80 mmHg. What symptoms have you experienced with this elevated blood pressure?"
    - If heart rate is 110 (abnormal): "Your heart rate of 110 bpm is above the normal range of 60-100 bpm. When did you first notice your heart rate being elevated?"
    - If all vitals normal: Return empty questions array with explanation "All vital signs are within normal ranges - no targeted questions needed"

    CRITICAL: Only generate questions for vital signs that are measurably outside the specified normal ranges. Do not generate general health questions.
    """
    
    try:
        print(f"Starting LLM API call for follow-up questions generation")
        response = call_gpt4(prompt, patient_data)
        print(f"LLM response received: {len(response) if response else 0} characters")
        
        if not response or response.strip() == "":
            raise Exception("Empty response from GPT-4")
        
        # Parse JSON response
        if response.startswith('```json'):
            response = response[7:-3]
        elif response.startswith('```'):
            response = response[3:-3]
        
        # Clean up the response
        response = response.strip()
        
        print(f"Parsing JSON response: {response[:200]}...")
        
        # Extract JSON from response (handle cases where LLM adds explanatory text)
        json_start = response.find('{')
        json_end = response.rfind('}') + 1
        
        if json_start == -1 or json_end == 0:
            raise Exception("No JSON object found in LLM response")
        
        json_content = response[json_start:json_end]
        questions_data = json.loads(json_content)
        
        # Validate the response structure
        if not questions_data.get('questions'):
            raise Exception("No questions found in LLM response")
        
        # Save to file storage
        if not patient_data.get('follow_up_questions'):
            patient_data['follow_up_questions'] = {}
        
        patient_data['follow_up_questions']['generated_questions'] = questions_data
        patient_data['follow_up_questions']['generated_at'] = datetime.now().isoformat()
        
        # Update LLM timestamp for this step
        update_llm_timestamp(4)
        
        # Save updated patient data
        save_patient_data(patient_data)
        
        print(f"Successfully generated {len(questions_data.get('questions', []))} follow-up questions")
        return jsonify({
            'success': True, 
            'questions': questions_data.get('questions', []), 
            'critical_flags': questions_data.get('critical_flags', []),
            'vital_analysis': questions_data.get('vital_analysis', {}),
            'source': 'llm_generated'
        })
        
    except json.JSONDecodeError as e:
        print(f"JSON parsing error in follow-up questions: {str(e)}")
        print(f"Raw response that failed to parse: {response if 'response' in locals() else 'No response'}")
        return jsonify({
            'success': False,
            'error': f'Failed to parse LLM response: {str(e)}',
            'raw_response': response if 'response' in locals() else None
        })
        
    except Exception as e:
        print(f"Critical error in follow-up questions generation: {str(e)}")
        return jsonify({
            'success': False,
            'error': f'Failed to generate follow-up questions: {str(e)}',
            'message': 'Please check your internet connection and try again.'
        })

@app.route('/save_followup_answers', methods=['POST'])
def save_followup_answers():
    if not validate_session_step(3):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    # Check if this is a modification of existing data
    existing_answers = session['patient_data'].get('follow_up_questions', {}).get('answers', {})
    is_modification = bool(existing_answers)
    
    answers = request.json.get('answers', {})
    
    session['patient_data']['follow_up_questions']['answers'] = answers
    session['patient_data']['follow_up_questions']['completed_at'] = datetime.now().isoformat()
    session['patient_data']['step_completed'] = 4
    
    # Update data timestamp for this step
    update_data_timestamp(4)
    
    # If this is a modification, invalidate downstream steps
    if is_modification:
        invalidate_downstream_steps(4)
    
    session.modified = True
    
    return jsonify({'success': True, 'message': 'Follow-up answers saved successfully'})

# Enhanced Step 3 Routes
@app.route('/get_patient_summary', methods=['GET'])
def get_patient_summary():
    """Get patient summary from previous steps"""
    if not validate_session_step(3):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    patient_data = session['patient_data']
    registration = patient_data.get('registration', {})
    
    # Extract patient name from multiple possible fields
    patient_name = (registration.get('full_name') or 
                   registration.get('name') or 
                   registration.get('patient_name') or 
                   'Not provided')
    
    # Extract contact information
    phone = registration.get('phone') or registration.get('phone_number') or ''
    email = registration.get('email') or ''
    patient_contact = f"{phone} {email}".strip() or 'Not provided'
    
    # Check if emergency contact already set
    emergency_contact = registration.get('emergency_contact') or 'Not set'
    
    return jsonify({
        'success': True,
        'patient_name': patient_name,
        'patient_contact': patient_contact,
        'emergency_contact': emergency_contact
    })

@app.route('/analyze_medical_report', methods=['POST'])
def analyze_medical_report():
    """Analyze uploaded medical reports using AI"""
    if not validate_session_step(3):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    try:
        data = request.get_json()
        file_data = data.get('file_data')
        file_name = data.get('file_name')
        file_type = data.get('file_type')
        category = data.get('category')  # laboratory, medical_image, signal
        report_type = data.get('report_type', '')
        
        if not file_data:
            return jsonify({'success': False, 'error': 'No file data provided'})
        
        # Create specialized prompt based on category
        if category == 'laboratory':
            prompt = f"""
            Analyze this laboratory test report image. Extract and interpret all test results, values, and clinical significance.

            FILE: {file_name}
            
            Provide a comprehensive analysis including:
            1. All test names and values
            2. Normal ranges for each test
            3. Which values are abnormal (mark clearly)
            4. Clinical significance of abnormal results
            5. Potential health implications
            6. Recommendations for follow-up
            7. Critical flags if any values are concerning
            
            Format your response as JSON:
            {{
                "summary": "Overall interpretation of lab results",
                "key_findings": ["List of important findings"],
                "abnormal_values": [
                    {{"test": "Test name", "value": "Result", "normal_range": "Range", "significance": "Clinical meaning"}}
                ],
                "recommendations": ["Specific recommendations"],
                "critical_flags": ["Any critical/urgent findings"],
                "confidence": 95,
                "critical": true/false
            }}
            """
        elif category == 'medical_image':
            prompt = f"""
            Analyze this medical imaging report/scan. Identify anatomical structures, findings, and clinical interpretations.

            FILE: {file_name}
            IMAGE TYPE: {report_type}
            
            Provide detailed analysis including:
            1. Type of imaging study identified
            2. Anatomical structures visible
            3. Normal vs abnormal findings
            4. Pathological changes if any
            5. Clinical significance
            6. Differential diagnoses if applicable
            7. Recommendations for follow-up
            
            Format your response as JSON:
            {{
                "summary": "Overall interpretation of imaging",
                "imaging_type": "Confirmed type of scan",
                "key_findings": ["Important radiological findings"],
                "normal_structures": ["Normal anatomical findings"],
                "abnormal_findings": ["Pathological findings"],
                "clinical_significance": "Medical interpretation",
                "recommendations": ["Follow-up recommendations"],
                "critical_flags": ["Urgent findings requiring immediate attention"],
                "confidence": 90,
                "critical": true/false
            }}
            """
        elif category == 'signal':
            prompt = f"""
            Analyze this signal/trace report (ECG, EEG, etc.). Interpret the waveforms, rhythms, and clinical findings.

            FILE: {file_name}
            SIGNAL TYPE: {report_type}
            
            Provide comprehensive analysis including:
            1. Type of signal study confirmed
            2. Rhythm analysis (if ECG)
            3. Wave morphology and intervals
            4. Normal vs abnormal patterns
            5. Clinical interpretation
            6. Potential diagnoses
            7. Urgency level of findings
            
            Format your response as JSON:
            {{
                "summary": "Overall interpretation of signal study",
                "signal_type": "Confirmed type of study",
                "rhythm_analysis": "Rhythm interpretation (if applicable)",
                "key_findings": ["Important signal findings"],
                "normal_parameters": ["Normal measurements/patterns"],
                "abnormal_findings": ["Pathological patterns"],
                "clinical_interpretation": "Medical significance",
                "recommendations": ["Clinical recommendations"],
                "critical_flags": ["Urgent findings"],
                "confidence": 92,
                "critical": true/false
            }}
            """
        else:
            return jsonify({'success': False, 'error': 'Invalid report category'})
        
        # Call OpenAI API for analysis
        response = openai_client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{file_type};base64,{file_data}"
                            }
                        }
                    ]
                }
            ],
            max_tokens=1500,
            temperature=0.3
        )
        
        content = response.choices[0].message.content.strip()
        print(f"OpenAI Response for {file_name}: {content[:200]}...")  # Debug log
        
        # Check if content is empty
        if not content:
            print("Empty response from OpenAI API")
            return jsonify({'success': False, 'error': 'Empty response from AI analysis'})
        
        # Parse JSON response
        if content.startswith('```json'):
            content = content[7:-3]
        elif content.startswith('```'):
            content = content[3:-3]
        
        try:
            analysis = json.loads(content)
        except json.JSONDecodeError as e:
            print(f"JSON parsing error in medical report analysis: {str(e)}")
            print(f"Raw content that failed to parse: {content}")
            # Try to extract JSON from mixed content
            import re
            json_match = re.search(r'\{.*\}', content, re.DOTALL)
            if json_match:
                try:
                    analysis = json.loads(json_match.group())
                except:
                    return jsonify({'success': False, 'error': 'Failed to parse AI response - invalid JSON format'})
            else:
                return jsonify({'success': False, 'error': 'No valid JSON found in AI response'})
        
        # Store analysis in session
        if 'medical_reports_analysis' not in session['patient_data']:
            session['patient_data']['medical_reports_analysis'] = []
        
        session['patient_data']['medical_reports_analysis'].append({
            'file_name': file_name,
            'category': category,
            'report_type': report_type,
            'analysis': analysis,
            'analyzed_at': datetime.now().isoformat()
        })
        session.modified = True
        
        return jsonify({
            'success': True,
            'analysis': analysis
        })
        
    except Exception as e:
        print(f"Error analyzing medical report: {str(e)}")
        return jsonify({'success': False, 'error': f'Analysis failed: {str(e)}'})

@app.route('/save_step4_assessment', methods=['POST'])
def save_step4_assessment():
    """Save comprehensive Step 4 clinical assessment"""
    if not validate_session_step(2):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    try:
        # Get form data
        form_data = request.form.to_dict()
        
        # Extract emergency contact information
        emergency_contact = {
            'name': form_data.get('emergency_contact_name'),
            'phone': form_data.get('emergency_contact_phone'),
            'relationship': form_data.get('emergency_contact_relationship')
        }
        
        # Extract medications
        medications = {
            'diabetes': form_data.get('diabetes_medications', ''),
            'blood_pressure': form_data.get('bp_medications', ''),
            'asthma': form_data.get('asthma_medications', ''),
            'heart_condition': form_data.get('heart_medications', ''),
            'other': form_data.get('other_medications', '')
        }
        
        # Extract AI question responses
        ai_responses = {}
        for key, value in form_data.items():
            if key.startswith('ai_question_'):
                ai_responses[key] = value
        
        # Get uploaded files analysis from request - store minimal data
        uploaded_files_analysis = request.form.get('uploaded_files_analysis', '{}')
        try:
            uploaded_files_data = json.loads(uploaded_files_analysis)
            # Only store essential info, not full AI responses
            files_summary = {}
            for file_type, data in uploaded_files_data.items():
                if isinstance(data, dict) and 'uploaded' in data:
                    files_summary[file_type] = {'uploaded': data['uploaded']}
        except:
            files_summary = {}
        
        # Store assessment data to file storage instead of session
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        step4_assessment = {
            'emergency_contact': emergency_contact,
            'medications': medications,
            'ai_responses': ai_responses,  # Store full responses in file
            'files_uploaded': files_summary,
            'completed_at': datetime.now().isoformat()
        }
        
        patient_data['step4_assessment'] = step4_assessment
        patient_data['step_completed'] = 4
        
        # Save to file
        if save_patient_data(patient_data):
            print("Step 4 assessment saved successfully to file")
        else:
            print("ERROR: Failed to save Step 4 assessment to file")
            return jsonify({'success': False, 'error': 'Failed to save assessment data'})
        
        # Update data timestamp
        update_data_timestamp(4)
        
        # Keep minimal data in session
        if 'patient_data' not in session:
            session['patient_data'] = {}
        session['patient_data']['step_completed'] = 4
        session.modified = True
        
        return jsonify({
            'success': True,
            'message': 'Clinical assessment saved successfully'
        })
        
    except Exception as e:
        print(f"Error saving Step 4 assessment: {str(e)}")
        return jsonify({'success': False, 'error': f'Failed to save assessment: {str(e)}'})

# Step 5: Open-ended Complaints
@app.route('/step5')
def step5():
    if not validate_session_step(4):
        return redirect('/')
    return render_template('step5.html')

@app.route('/save_complaints', methods=['POST'])
def save_complaints():
    if not validate_session_step(4):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    # Check if this is a modification of existing data using file storage
    patient_data = load_patient_data()
    existing_complaints = patient_data.get('complaints', {}) if patient_data else {}
    is_modification = bool(existing_complaints)
    
    complaint_text = request.form.get('complaint_text', '')
    
    # Use LLM to extract and structure complaint information
    prompt = f"""
    As a medical AI, analyze the following patient complaint and extract detailed structured information.

    PATIENT COMPLAINT: "{complaint_text}"

    PATIENT BACKGROUND:
    - Personal Info: {session['patient_data'].get('personal_info', {})}
    - Vital Signs: {session['patient_data'].get('vital_signs', {})}
    - Medical History: {session['patient_data'].get('medical_history', {})}

    TASK: Extract and structure the complaint into a comprehensive medical format. Analyze ONLY what the patient has described - do not infer or add symptoms not mentioned.

    Respond with ONLY a valid JSON object in this exact format:
    {{
        "chief_complaint": "Primary complaint in concise medical terms",
        "symptoms": [
            {{
                "symptom": "exact symptom name from patient description",
                "onset": "when it started based on patient's words",
                "duration": "how long it has lasted",
                "severity": "severity level described by patient",
                "quality": "how patient describes the symptom",
                "location": "anatomical location if patient specified",
                "radiation": "if patient mentions spreading/radiating",
                "timing": "pattern described by patient",
                "exacerbating_factors": "what patient says makes it worse",
                "relieving_factors": "what patient says helps",
                "associated_symptoms": ["other symptoms patient mentioned"]
            }}
        ],
        "medical_labels": ["standardized medical terms matching patient's description"],
        "urgency_level": "low|medium|high|critical based on described symptoms",
        "red_flags": ["concerning symptoms from description requiring immediate attention"],
        "confidence": 85
    }}

    IMPORTANT: 
    - Extract ONLY what the patient explicitly described
    - Do not add medical interpretations not stated by the patient
    - Match the patient's exact words and descriptions
    - Base urgency level strictly on described symptoms
    - Ensure JSON is properly formatted with no extra text
    """
    
    try:
        print(f"Making API call to analyze complaint: {complaint_text[:100]}...")
        response = call_gpt4(prompt, session['patient_data'])
        print(f"Raw GPT-4 response: {response[:200]}...")
        
        # Clean the response to extract JSON
        response = response.strip()
        if response.startswith('```json'):
            response = response[7:]
        if response.endswith('```'):
            response = response[:-3]
        
        # Find JSON object boundaries
        start_idx = response.find('{')
        end_idx = response.rfind('}') + 1
        
        if start_idx != -1 and end_idx > start_idx:
            json_str = response[start_idx:end_idx]
            print(f"Extracted JSON: {json_str[:200]}...")
            structured_complaints = json.loads(json_str)
        else:
            raise ValueError("No valid JSON found in response")
        
        # Validate required fields
        if not isinstance(structured_complaints, dict):
            raise ValueError("Response is not a valid JSON object")
        
        # Ensure all required fields exist with defaults
        structured_complaints.setdefault('chief_complaint', 'Patient complaint analysis')
        structured_complaints.setdefault('symptoms', [])
        structured_complaints.setdefault('medical_labels', [])
        structured_complaints.setdefault('urgency_level', 'medium')
        structured_complaints.setdefault('red_flags', [])
        structured_complaints.setdefault('confidence', 75)
        
        print(f"Successfully parsed structured complaints: {len(structured_complaints.get('symptoms', []))} symptoms identified")
        
        # Store complaint data in file instead of session
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
        
        complaints_data = {
            'raw_text': complaint_text,  # Store full text now that we're using files
            'symptoms_count': len(structured_complaints.get('symptoms', [])),
            'chief_complaint': structured_complaints.get('chief_complaint', ''),
            'urgency_level': structured_complaints.get('urgency_level', 'medium'),
            'completed_at': datetime.now().isoformat()
        }
        
        patient_data['complaints'] = complaints_data
        patient_data['step_completed'] = 5
        
        print(f"DEBUG: Saving complaints data to file: {len(complaint_text)} characters")
        
        # Save to file
        if save_patient_data(patient_data):
            print(f"DEBUG: Successfully saved complaints data")
        else:
            print(f"ERROR: Failed to save complaints data")
        
        # Update data and LLM timestamps for this step
        update_data_timestamp(4)
        update_llm_timestamp(4)
        
        # If this is a modification, invalidate downstream steps
        if is_modification:
            invalidate_downstream_steps(4)
        
        # Keep only minimal data in session
        if 'patient_data' not in session:
            session['patient_data'] = {}
        session['patient_data']['step_completed'] = 5
        session.modified = True
        
        return jsonify({'success': True, 'structured_data': structured_complaints})
        
    except Exception as e:
        print(f"Error in LLM analysis: {str(e)}")
        
        # Create fallback structured analysis
        structured_complaints = {
            'chief_complaint': complaint_text[:100] + '...' if len(complaint_text) > 100 else complaint_text,
            'symptoms': [
                {
                    'symptom': 'Patient-described symptoms',
                    'onset': 'As described by patient',
                    'duration': 'Not specified',
                    'severity': 'Not specified',
                    'quality': complaint_text[:200] + '...' if len(complaint_text) > 200 else complaint_text,
                    'location': 'Not specified',
                    'radiation': 'Not specified',
                    'timing': 'Not specified',
                    'exacerbating_factors': 'Not specified',
                    'relieving_factors': 'Not specified',
                    'associated_symptoms': []
                }
            ],
            'medical_labels': ['Patient complaint'],
            'urgency_level': 'medium',
            'red_flags': [],
            'confidence': 30,
            'fallback': True,
            'error': str(e)
        }
        
        # Save raw complaint with fallback structure to file
        patient_data = load_patient_data()
        if not patient_data:
            patient_data = {'created_at': datetime.now().isoformat()}
            
        complaints_data = {
            'raw_text': complaint_text,  # Store full text
            'analysis_method': 'fallback',
            'symptoms_count': 1,
            'urgency_level': 'medium',
            'completed_at': datetime.now().isoformat()
        }
        
        patient_data['complaints'] = complaints_data
        patient_data['step_completed'] = 5
        
        print(f"DEBUG: Saving fallback complaints data to file")
        
        # Save to file
        save_patient_data(patient_data)
        
        # Update data timestamp even on error
        update_data_timestamp(4)
        
        # If this is a modification, invalidate downstream steps
        if is_modification:
            invalidate_downstream_steps(4)
        
        # Keep only minimal data in session
        if 'patient_data' not in session:
            session['patient_data'] = {}
        session['patient_data']['step_completed'] = 5
        session.modified = True
        
        return jsonify({'success': True, 'structured_data': structured_complaints, 'fallback': True})

# Step 6: Enhanced LLM Complaint Analysis
@app.route('/step6')
def step6():
    # Use file storage for validation
    try:
        patient_data = load_patient_data()
        if not patient_data:
            print("Step 6 access denied: No patient data file")
            return redirect('/')
        
        # Check if user has at least started the process (has registration or complaints)
        has_registration = 'registration' in patient_data
        has_complaints = 'complaints' in patient_data
        
        if not (has_registration or has_complaints):
            print("Step 6 access denied: No registration or complaints data")
            return redirect('/')
        
        print(f"Step 6 access granted - Registration: {has_registration}, Complaints: {has_complaints}")
        return render_template('step6.html')
        
    except Exception as e:
        print(f"Error accessing Step 6: {str(e)}")
        return redirect('/')

@app.route('/analyze_complaints', methods=['POST'])
def analyze_complaints():
    print("=== ANALYZE COMPLAINTS ENDPOINT CALLED ===")
    
    # Use file storage instead of session
    try:
        patient_data = load_patient_data()
        if not patient_data:
            print("ERROR: No patient data found in file")
            return jsonify({'success': False, 'error': 'No patient data found'})
        
        print(f"Patient data keys: {list(patient_data.keys())}")
        
        # Check if complaints exist and have text
        complaints_data = patient_data.get('complaints')
        print(f"Complaints data: {complaints_data}")
        print(f"Complaints data type: {type(complaints_data)}")
        
        if not complaints_data or not isinstance(complaints_data, dict):
            print("ERROR: No complaints data or not a dict")
            return jsonify({'success': False, 'error': 'Please enter your complaints in Step 4 first'})
        
        # Check if raw_text exists
        raw_text = complaints_data.get('raw_text', '')
        print(f"Raw text found: '{raw_text[:100]}...' (length: {len(raw_text)})")
        
        if not raw_text:
            print("ERROR: No raw text in complaints")
            return jsonify({'success': False, 'error': 'No symptom description found. Please go back to Step 4 and describe your symptoms.'})
        
        print(f"Complaints data structure: {complaints_data}")
        
    except Exception as e:
        print(f"ERROR in file data loading: {str(e)}")
        return jsonify({'success': False, 'error': f'Data loading error: {str(e)}'})
    
    print("Generating enhanced complaint analysis...")
    
    try:
        # Extract complaint text from Step 4
        complaint_text = ""
        if patient_data.get('complaints'):
            complaint_text = patient_data['complaints'].get('raw_text', '')
        
        print(f"Complaint text found: {len(complaint_text)} characters")
        
        if not complaint_text:
            print("ERROR: No complaint text found")
            return jsonify({'success': False, 'error': 'No symptom description found. Please go back to Step 4 and describe your symptoms.'})
        
        # Extract vital signs data for analysis
        vitals_data = patient_data.get('vitals', {})
        registration_data = patient_data.get('registration', {})
        
        print(f"Vitals data keys: {list(vitals_data.keys()) if vitals_data else 'None'}")
        print(f"Registration data keys: {list(registration_data.keys()) if registration_data else 'None'}")
        
        # Check for out of range vitals
        vital_concerns = []
        if vitals_data.get('temperature'):
            temp = float(vitals_data['temperature'])
            if temp > 100.4:
                vital_concerns.append(f"Elevated temperature: {temp}°F")
            elif temp < 96.0:
                vital_concerns.append(f"Low temperature: {temp}°F")
        
        if vitals_data.get('blood_pressure_systolic') and vitals_data.get('blood_pressure_diastolic'):
            systolic = int(vitals_data['blood_pressure_systolic'])
            diastolic = int(vitals_data['blood_pressure_diastolic'])
            if systolic > 140 or diastolic > 90:
                vital_concerns.append(f"High blood pressure: {systolic}/{diastolic}")
            elif systolic < 90 or diastolic < 60:
                vital_concerns.append(f"Low blood pressure: {systolic}/{diastolic}")
        
        if vitals_data.get('heart_rate'):
            hr = int(vitals_data['heart_rate'])
            if hr > 100:
                vital_concerns.append(f"Elevated heart rate: {hr} bpm")
            elif hr < 60:
                vital_concerns.append(f"Low heart rate: {hr} bpm")
        
        print(f"Vital concerns identified: {vital_concerns}")
        
    except Exception as e:
        print(f"ERROR in data extraction phase: {str(e)}")
        return jsonify({'success': False, 'error': f'Error processing patient data: {str(e)}'})
    
    # Continue with the prompt and AI analysis
    try:
        prompt = f"""
You are an expert medical AI analyzing patient symptoms to generate intelligent diagnostic questions. 

PATIENT COMPLAINT: "{complaint_text}"

PATIENT CONTEXT:
Registration: {json.dumps(registration_data, indent=2)}
Vitals: {json.dumps(vitals_data, indent=2)}
Vital Concerns: {vital_concerns}

CRITICAL ANALYSIS REQUIREMENTS:

1. SYMPTOM CATEGORIZATION: Analyze the complaint text and categorize symptoms by:
   - ONSET: When/how symptoms started
   - DURATION: How long symptoms have persisted
   - FREQUENCY: How often symptoms occur
   - INTENSITY: Severity and progression of symptoms
   - QUALITY: Nature and characteristics of symptoms
   - TRIGGERS: What makes symptoms worse/better
   - ASSOCIATED SYMPTOMS: Related symptoms

2. INTELLIGENT QUESTION GENERATION: 
   - Generate 10-15 specific diagnostic questions based on the actual symptoms mentioned
   - Focus on onset, duration, frequency, intensity, quality, triggers, and associated symptoms
   - Each question should have 4-6 contextually appropriate options
   - Options should be medically relevant to the specific symptoms described
   - DO NOT use generic options - tailor them to the patient's specific complaint

3. QUESTION CATEGORIES TO PRIORITIZE:
   - Onset questions: "When did your [specific symptom] begin?"
   - Duration questions: "How long have you had [specific symptom]?"
   - Frequency questions: "How often do you experience [specific symptom]?"
   - Intensity questions: "How would you describe the severity of your [specific symptom]?"
   - Quality questions: "What does your [specific symptom] feel like?"
   - Trigger questions: "What makes your [specific symptom] worse/better?"
   - Pattern questions: "When do you typically experience [specific symptom]?"

4. CONTEXTUAL ANALYSIS: Also provide basic feature analysis and correlations.

RESPONSE FORMAT (JSON):
{{
    "complaint_labels": [
        {{
            "label": "Specific medical term for reported symptom",
            "primary": true/false,
            "extracted_from": "Exact text from patient complaint",
            "clinical_significance": "Why this symptom is medically important"
        }}
    ],
    "correlated_questions": [
        {{
            "question": "Specific question about onset/duration/frequency/intensity/quality/triggers based on patient's actual symptoms",
            "purpose": "What diagnostic information this question provides",
            "category": "onset|duration|frequency|intensity|quality|triggers|pattern|associated_symptoms",
            "symptom_focus": "The specific symptom this question addresses",
            "options": [
                {{
                    "value": "unique_option_key",
                    "text": "Contextually appropriate option text specific to the symptom",
                    "clinical_significance": "What this specific answer would indicate medically"
                }}
            ]
        }}
    ],
    "features_for_labels": [
        {{
            "label": "symptom label",
            "features": [
                {{
                    "feature": "Clinical characteristic",
                    "value": "Present/Severity/Description",
                    "clinical_relevance": "Diagnostic importance"
                }}
            ]
        }}
    ],
    "feature_label_matrix": [
        {{
            "feature": "Clinical finding",
            "associated_labels": ["related symptoms"],
            "strength": "strong|moderate|weak",
            "diagnostic_value": "How this helps with diagnosis"
        }}
    ],
    "correlated_labels": [
        {{
            "primary_label": "Main symptom",
            "correlated_label": "Related symptom",
            "correlation_type": "commonly_associated|causal|temporal",
            "clinical_significance": "Medical relationship",
            "example": "Clinical example"
        }}
    ],
    "medical_imaging_recommendations": [
        {{
            "imaging_type": "Specific test type",
            "reason": "Why this test is recommended for the reported symptoms",
            "urgency": "immediate|routine|follow_up",
            "uploadable": true,
            "target_labels": ["symptoms this test addresses"]
        }}
    ]
}}

EXAMPLES OF GOOD SYMPTOM-SPECIFIC QUESTIONS:

For "headache": 
- "Where exactly is your headache located?" (frontal, temporal, occipital, all over)
- "How would you describe the pain?" (throbbing, stabbing, dull ache, pressure-like)
- "When do your headaches typically occur?" (morning, evening, after stress, no pattern)

For "chest pain":
- "What does the chest pain feel like?" (crushing, sharp, burning, tight)
- "Does the pain spread anywhere?" (arm, neck, jaw, back, stays localized)
- "What were you doing when the pain started?" (at rest, during activity, while sleeping)

Generate questions that are THIS specific and relevant to the actual symptoms described in the patient complaint.
"""

        print(f"Making GPT-4 API call for enhanced complaint analysis...")
        response = call_gpt4(prompt, patient_data)
        print(f"GPT-4 response received: {len(response) if response else 0} characters")
        
        if not response or response.strip() == "":
            raise Exception("Empty response from GPT-4")
        
        # Clean the response
        if response.startswith('```json'):
            response = response[7:-3]
        elif response.startswith('```'):
            response = response[3:-3]
        
        response = response.strip()
        
        analysis_data = json.loads(response)
        
        session['patient_data']['complaint_analysis'] = {
            'analysis': analysis_data,
            'completed_at': datetime.now().isoformat()
        }
        session['patient_data']['step_completed'] = 5
        
        session.modified = True
        
        return jsonify({'success': True, 'analysis': analysis_data})
        
    except json.JSONDecodeError as e:
        print(f"JSON decode error: {str(e)}")
        print(f"Raw response: {response}")
        # Return fallback analysis
        fallback_analysis = generate_fallback_analysis(patient_data)
        session['patient_data']['complaint_analysis'] = {
            'analysis': fallback_analysis,
            'completed_at': datetime.now().isoformat(),
            'fallback': True
        }
        session['patient_data']['step_completed'] = 5
        session.modified = True
        return jsonify({'success': True, 'analysis': fallback_analysis, 'fallback': True})
        
    except Exception as e:
        print(f"Error in complaint analysis: {str(e)}")
        # Return fallback analysis
        fallback_analysis = generate_fallback_analysis(patient_data)
        session['patient_data']['complaint_analysis'] = {
            'analysis': fallback_analysis,
            'completed_at': datetime.now().isoformat(),
            'fallback': True
        }
        session['patient_data']['step_completed'] = 5
        session.modified = True
        return jsonify({'success': True, 'analysis': fallback_analysis, 'fallback': True})

@app.route('/save_question_responses', methods=['POST'])
def save_question_responses():
    try:
        print(f"DEBUG: save_question_responses called")
        print(f"DEBUG: session has patient_data: {'patient_data' in session}")
        if 'patient_data' in session:
            print(f"DEBUG: current step_completed: {session['patient_data'].get('step_completed', 'None')}")
        
        if not validate_session_step(4):  # Changed from 5 to 4 - need complaints to be saved
            return jsonify({'success': False, 'error': 'Please complete previous steps'})
        
        responses = request.json.get('responses', {})
        print(f"DEBUG: received {len(responses)} responses")
        
        # Update session data
        session['patient_data']['question_responses'] = {
            'responses': responses,
            'completed_at': datetime.now().isoformat()
        }
        session['patient_data']['step_completed'] = 6  # Update step completion
        session.modified = True
        
        # Also update file storage
        patient_data = load_patient_data()
        if patient_data:
            patient_data['question_responses'] = {
                'responses': responses,
                'completed_at': datetime.now().isoformat()
            }
            patient_data['step_completed'] = 6
            save_patient_data(patient_data)
            print(f"DEBUG: also updated file storage, step_completed now: 6")
        
        print(f"DEBUG: successfully saved responses, step_completed now: 6")
        
        return jsonify({'success': True, 'message': 'Question responses saved successfully'})
    except Exception as e:
        print(f"ERROR in save_question_responses: {str(e)}")
        return jsonify({'success': False, 'error': f'Server error: {str(e)}'})

@app.route('/step7')
def step7():
    if not validate_session_step(6):
        return redirect('/')
    return render_template('step7.html')

@app.route('/generate_icd_diagnosis', methods=['POST'])
def generate_icd_diagnosis():
    if not validate_session_step(6):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    print("Generating comprehensive ICD diagnosis...")
    patient_data = session['patient_data']
    
    # Extract all available data
    registration_data = patient_data.get('registration', {})
    vitals_data = patient_data.get('vitals', {})
    follow_up_answers = patient_data.get('follow_up_questions', {}).get('answers', {})
    complaints_data = patient_data.get('complaints', {})
    complaint_analysis = patient_data.get('complaint_analysis', {}).get('analysis', {})
    question_responses = patient_data.get('question_responses', {}).get('responses', {})
    medical_images = patient_data.get('medical_images', [])
    
    # Create comprehensive medical profile
    prompt = f"""
    COMPREHENSIVE MEDICAL DIAGNOSIS ANALYSIS

    You are a highly experienced diagnostic physician with extensive knowledge of medical textbooks, clinical patterns, symptom correlations, and ICD-10 coding. Analyze ALL the provided patient data as a complete medical picture of ONE PATIENT and provide the most accurate ICD-10 diagnostic codes.

    COMPLETE PATIENT PROFILE:
    
    PATIENT DEMOGRAPHICS & REGISTRATION:
    {json.dumps(registration_data, indent=2)}
    
    VITAL SIGNS:
    {json.dumps(vitals_data, indent=2)}
    
    FOLLOW-UP QUESTIONNAIRE RESPONSES:
    {json.dumps(follow_up_answers, indent=2)}
    
    PATIENT COMPLAINT (RAW DESCRIPTION):
    {json.dumps(complaints_data, indent=2)}
    
    AI SYMPTOM ANALYSIS:
    {json.dumps(complaint_analysis, indent=2)}
    
    DETAILED SYMPTOM RESPONSES:
    {json.dumps(question_responses, indent=2)}
    
    MEDICAL IMAGES/TESTS UPLOADED:
    {json.dumps(medical_images, indent=2)}

    DIAGNOSTIC REQUIREMENTS:
    1. Consider ALL symptoms, demographics, vitals, and responses as interconnected data points for ONE patient
    2. Focus heavily on CURRENT PRIMARY SYMPTOMS but correlate with ALL available data
    3. Use medical textbook knowledge to identify symptom patterns and correlations
    4. Generate EXACTLY 5-7 most likely ICD-10 codes (1 primary + 4-6 differential) with confidence levels
    5. Provide detailed medical reasoning for each diagnosis
    6. Consider differential diagnosis principles
    7. Account for age, gender, vital signs abnormalities, and symptom duration
    8. Prioritize diagnoses based on symptom severity and clinical presentation
    9. Ensure all 5-7 diagnoses are ranked by confidence (highest to lowest)

    RESPONSE FORMAT (JSON):
    {{
        "top_icd_diagnoses": [
            {{
                "rank": 1,
                "icd_code": "Primary ICD-10 code",
                "disease_name": "Primary disease name",
                "confidence_percentage": 85,
                "reasoning": "Detailed medical reasoning considering all patient data, symptom patterns, demographics, and clinical correlations",
                "supporting_symptoms": ["symptom1", "symptom2"],
                "supporting_vitals": ["vital_sign1", "vital_sign2"],
                "textbook_reference": "Medical textbook pattern or clinical guideline reference",
                "diagnosis_type": "primary"
            }},
            {{
                "rank": 2,
                "icd_code": "ICD-10 code",
                "disease_name": "Disease name",
                "confidence_percentage": 75,
                "reasoning": "Medical reasoning explaining why this diagnosis fits the patient profile",
                "supporting_symptoms": ["symptom1", "symptom2"],
                "supporting_vitals": ["vital_sign1"],
                "textbook_reference": "Clinical pattern reference",
                "exclusion_factors": "What makes this less likely than primary diagnosis",
                "diagnosis_type": "differential"
        ],
        "clinical_summary": {{
            "chief_complaint": "Primary patient concern",
            "symptom_duration": "Timeline of symptoms",
            "severity_assessment": "mild|moderate|severe|critical",
            "red_flags_identified": ["any concerning symptoms"],
            "demographic_factors": "How age/gender/history affects diagnosis",
            "vital_signs_interpretation": "Clinical significance of abnormal vitals"
        }},
        "recommendations": {{
            "immediate_actions": ["immediate care recommendations"],
            "further_testing": ["recommended additional tests"],
            "specialist_referral": "specialist type if needed",
            "monitoring_instructions": "what to watch for"
        }}
    }}

    IMPORTANT: Generate EXACTLY 5-7 ICD diagnoses in the top_icd_diagnoses array, ranked by confidence from highest to lowest. The first diagnosis should have "diagnosis_type": "primary" and the rest should have "diagnosis_type": "differential".
    Generate comprehensive, medically accurate ICD-10 diagnosis based on the complete patient presentation.
    """
    
    try:
        print(f"Making GPT-4 API call for ICD diagnosis...")
        response = call_gpt4(prompt, patient_data)
        print(f"GPT-4 response received: {len(response) if response else 0} characters")
        
        if not response or response.strip() == "":
            raise Exception("Empty response from GPT-4")
        
        # Clean the response
        if response.startswith('```json'):
            response = response[7:-3]
        elif response.startswith('```'):
            response = response[3:-3]
        
        response = response.strip()
        
        diagnosis_data = json.loads(response)
        
        session['patient_data']['diagnosis'] = {
            'icd_analysis': diagnosis_data,
            'completed_at': datetime.now().isoformat()
        }
        session['patient_data']['step_completed'] = 7  # Final step completion
        
        session.modified = True
        
        return jsonify({'success': True, 'diagnosis': diagnosis_data})
        
    except json.JSONDecodeError as e:
        print(f"JSON decode error: {str(e)}")
        print(f"Raw response: {response}")
        return jsonify({'success': False, 'error': f'Failed to parse AI response: {str(e)}'})
        
    except Exception as e:
        print(f"Error in ICD diagnosis: {str(e)}")
        return jsonify({'success': False, 'error': f'Failed to generate diagnosis: {str(e)}'})

@app.route('/upload_medical_image', methods=['POST'])
def upload_medical_image():
    if not validate_session_step(5):
        return jsonify({'success': False, 'error': 'Please complete previous steps'})
    
    if 'medical_image' not in request.files:
        return jsonify({'success': False, 'error': 'No file uploaded'})
    
    file = request.files['medical_image']
    image_type = request.form.get('image_type', '')
    description = request.form.get('description', '')
    
    if file.filename == '':
        return jsonify({'success': False, 'error': 'No file selected'})
    
    # In a real implementation, you would save the file and store its path
    # For now, we'll just store the metadata
    if 'medical_images' not in session['patient_data']:
        session['patient_data']['medical_images'] = []
    
    session['patient_data']['medical_images'].append({
        'filename': file.filename,
        'image_type': image_type,
        'description': description,
        'uploaded_at': datetime.now().isoformat()
    })
    
    session.modified = True
    
    return jsonify({'success': True, 'message': 'Medical image uploaded successfully'})

if __name__ == '__main__':
    api_key = os.getenv('OPENAI_API_KEY')
    print(f"OpenAI API Key loaded: {'Yes' if api_key else 'No'}")
    if api_key:
        print(f"API Key starts with: {api_key[:10]}...")
    app.run(host='0.0.0.0', port=5006, debug=True)

# Report generation
@app.route('/report')
def report():
    if not validate_session_step(7):
        return redirect('/')
    
    patient_data = session['patient_data']
    return render_template('report.html', data=patient_data)

# Fallback function removed - always use LLM API for Step 3
# This ensures no hardcoded questions are ever generated

def analyze_vital_signs_for_debugging(vitals_data):
    """Debug function to help identify vital signs analysis issues"""
    analysis = []
    
    if not vitals_data:
        analysis.append("No vital signs data found")
        return analysis
    
    # Analyze each vital sign
    for key, value in vitals_data.items():
        if value and str(value).strip():
            try:
                numeric_value = float(str(value).replace('°F', '').replace('°C', '').replace('%', '').replace('mmHg', '').strip())
                analysis.append(f"{key}: {value} (numeric: {numeric_value})")
            except:
                analysis.append(f"{key}: {value} (non-numeric)")
        else:
            analysis.append(f"{key}: empty or None")
    
    return analysis

# Test route for API connectivity
@app.route('/api_test')
def api_test():
    try:
        test_response = call_gpt4("Say 'API connection successful' if you can see this message.")
        return jsonify({'success': True, 'response': test_response})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/debug_session')
def debug_session():
    """Debug endpoint to check session state"""
    try:
        patient_data = session.get('patient_data', {})
        return jsonify({
            'success': True,
            'step_completed': patient_data.get('step_completed', 0),
            'has_patient_data': 'patient_data' in session,
            'registration_complete': bool(patient_data.get('registration')),
            'vitals_complete': bool(patient_data.get('vitals')),
            'followup_complete': bool(patient_data.get('follow_up_questions', {}).get('answers')),
            'complaints_complete': bool(patient_data.get('complaints')),
            'has_complaints': 'complaints' in patient_data,
            'session_keys': list(session.keys()),
            'patient_data_keys': list(patient_data.keys()) if patient_data else []
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        })

# Main application code continues here
# if __name__ == '__main__':
#     api_key = os.getenv('OPENAI_API_KEY')
#     print(f"OpenAI API Key loaded: {'Yes' if api_key else 'No'}")
#     if api_key:
#         print(f"API Key starts with: {api_key[:10]}...")
#     app.run(debug=True)
    
    
# Main application code continues here
if __name__ == '__main__':
    api_key = os.getenv('OPENAI_API_KEY')
    print(f"OpenAI API Key loaded: {'Yes' if api_key else 'No'}")
    if api_key:
        print(f"API Key starts with: {api_key[:10]}...")
    app.run(host='0.0.0.0', port=5006, debug=True)

